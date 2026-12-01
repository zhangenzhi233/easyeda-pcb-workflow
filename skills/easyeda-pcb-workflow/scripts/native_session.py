"""Start a local EasyEDA Pro project, edit a selected document, or collect native exports.

Uses only the Python standard library and an installed EasyEDA Pro desktop CLI.
Set EASYEDA_CLI if the executable is not on PATH.
"""
import argparse
import base64
from collections import Counter
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from compare_enets import compare


def executable():
    configured = os.environ.get('EASYEDA_CLI')
    if configured:
        resolved = shutil.which(configured)
        if resolved:
            return resolved
        raise FileNotFoundError(f'EASYEDA_CLI does not point to an executable: {configured}')
    found = shutil.which('lceda-pro') or shutil.which('easyeda-pro')
    if found:
        return found
    raise FileNotFoundError('EasyEDA Pro CLI was not found on PATH. Set EASYEDA_CLI to the installed lceda-pro or easyeda-pro executable.')


def cli(*arguments, timeout=60):
    result = subprocess.run([executable(), *map(str,arguments),'--json'],capture_output=True,timeout=timeout)
    lines = result.stdout.decode('utf-8-sig',errors='replace').splitlines()
    for line in reversed(lines):
        if line.startswith('{'):
            reply=json.loads(line)
            if not reply.get('ok'):
                raise RuntimeError(str(reply.get('error',reply)))
            return reply.get('value')
    diagnostic = (result.stderr or result.stdout).decode('utf8',errors='replace')[-700:]
    raise RuntimeError(f'{arguments[0]} exited {result.returncode} without a JSON reply. {diagnostic}')


def invoke(session,code,args=None,timeout=60):
    return cli('invoke','--session',session,'--code',code,'--args',json.dumps(args or {},ensure_ascii=False),'--timeout',1000*timeout,timeout=timeout+12)


def create_project(folder):
    folder=Path(folder).resolve(); folder.mkdir(parents=True,exist_ok=True)
    if any(folder.iterdir()):
        raise FileExistsError(f'Choose an empty directory: {folder}')
    now=time.strftime('%Y-%m-%d %H:%M:%S')
    profile={k:{} for k in ('boards','schematics','sheets','pcbs','panels','blockSymbols','simSchematics','simSheets')}
    project={'name':folder.name,'created_at':now,'updated_at':now,'owner_uuid':'','creator_uuid':'','modifier_uuid':'','content':'','archive':False,'cbb_project':0,'thumb':'','ticket':1,'g_ticket':1,'boards':[],'block_symbol_attrs_groups':{},'default_sheet':'','branch_uuid':'','pcb_count':0,'format':'folder','profile':profile,'config':{}}
    path=folder/(folder.name+'.eprj3')
    path.write_text(json.dumps(project,ensure_ascii=False,indent=2),'utf8')
    return path


LIST="""
const project=await eda.dmt_Project.getCurrentProjectInfo();
const sheets=await eda.dmt_Schematic.getAllSchematicPagesInfo();
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
return {project:project?.friendlyName,projectUuid:project?.uuid,
  sheets:sheets?.map(x=>({name:x.name,uuid:x.uuid,schematicUuid:x.parentSchematicUuid})),
  pcbs:pcbs?.map(x=>({name:x.name,uuid:x.uuid,boardName:x.parentBoardName}))};
"""


def open_project(path):
    path=Path(path).resolve(strict=True)
    opened=cli('open','--path',path.as_posix(),'--headless','true')
    session=opened['sessionId']
    try:
        if Path(opened['path']).resolve()!=path or not opened.get('headless'):
            raise RuntimeError('Unexpected EDA project path or window mode')
        end=time.monotonic()+55
        last=None
        while time.monotonic()<end:
            try:
                last=invoke(session,LIST,timeout=10)
                if last.get('project')==path.stem and last.get('projectUuid') and (last.get('sheets') or last.get('pcbs')):
                    return {**opened,**last}
            except RuntimeError as error:
                last=str(error)
            time.sleep(.5)
        raise RuntimeError(f'Target project or its documents are not ready: {last}')
    except Exception:
        cli('session','close','--session',session)
        raise


def focus(session,uuid):
    tab=invoke(session,'return await eda.dmt_EditorControl.openDocument(__CLI__.args.uuid);',{'uuid':uuid})
    if not tab: raise RuntimeError('Could not open the requested document')
    active=invoke(session,'return await eda.dmt_EditorControl.activateDocument(__CLI__.args.tab);',{'tab':tab})
    if not active: raise RuntimeError('Could not activate the requested tab')
    end=time.monotonic()+40
    while time.monotonic()<end:
        result=invoke(session,"const d=await eda.dmt_SelectControl.getCurrentDocumentInfo();const ready=await eda.dmt_EditorControl.getDocumentReadyState(__CLI__.args.tab);return {document:d,ready};",{'tab':tab},timeout=10)
        current=result.get('document') or {}
        if current.get('uuid')==uuid and current.get('tabId')==tab and result.get('ready')=='ready': return current
        time.sleep(.4)
    raise RuntimeError('The active document and expected UUID did not match')


PACK="""
async function packed(file) {
  if (!file || !file.size) throw Error('Empty native export');
  const u=new Uint8Array(await file.arrayBuffer()); let data='';
  for(let i=0;i<u.length;i+=16384) data+=String.fromCharCode(...u.subarray(i,i+16384));
  return {bytes:u.length,base64:btoa(data)};
}
"""


def export_file(session,code,path):
    raw=invoke(session,PACK+code,timeout=130)
    data=base64.b64decode(raw['base64'],validate=True)
    if len(data)!=raw['bytes']: raise ValueError('Truncated native file')
    path.write_bytes(data)
    return {'file':path.name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}


def checked_exports(path,sheet,pcb,directory,drawings=False):
    directory=Path(directory).resolve(); directory.mkdir(parents=True,exist_ok=True)
    if any(directory.iterdir()):
        raise FileExistsError(f'Choose an empty evidence directory: {directory}')
    opened=open_project(path);session=opened['sessionId'];record={'project':opened,'outputs':{},'exportsComplete':False}
    try:
        if sheet not in {v['uuid'] for v in opened['sheets']} or pcb not in {v['uuid'] for v in opened['pcbs']}:
            raise ValueError('Sheet or PCB UUID is absent from the reopened project')
        record['sheet']=focus(session,sheet)
        erc=invoke(session,'return await eda.sch_Drc.check(true,false,true);',timeout=120)
        if not isinstance(erc,list): raise ValueError('Expected a schematic issue array')
        (directory/'schematic-erc.json').write_text(json.dumps(erc,ensure_ascii=False,indent=2),'utf8')
        record['schematicIssueCount']=len(erc)
        record['outputs']['schematic']=export_file(session,"return await packed(await eda.sch_ManufactureData.getNetlistFile('schematic','JLCEDA'));",directory/'schematic.enet')
        if drawings:
            record['outputs']['schematicDrawing']=export_file(session,"return await packed(await eda.sch_ManufactureData.getExportDocumentFile('schematic','PDF',{theme:'Default'},'Current Schematic',{range:'All',outputMethod:'Merged sheet'}));",directory/'schematic.pdf')
        record['pcb']=focus(session,pcb)
        drc=invoke(session,'return await eda.pcb_Drc.checkDetailed({includeGroups:true});',timeout=160)
        if not isinstance(drc,dict) or 'state' not in drc: raise ValueError('Missing PCB DRC result')
        (directory/'pcb-drc.json').write_text(json.dumps(drc,ensure_ascii=False,indent=2),'utf8')
        record['pcbDrc']={k:drc.get(k) for k in ('state','totalCount','failedItems')}
        record['outputs']['pcb']=export_file(session,"return await packed(await eda.pcb_ManufactureData.getNetlistFile('pcb','JLCEDA'));",directory/'pcb.enet')
        record['outputs']['gerber']=export_file(session,"return await packed(await eda.pcb_ManufactureData.getGerberFile('manufacture',false,'mm',{integerNumber:4,decimalNumber:6}));",directory/'gerber.zip')
        if drawings:
            record['outputs']['pcbDrawing']=export_file(session,"return await packed(await eda.pcb_ManufactureData.getPdfFile('PCB','paged',{displayAttributesAsMenu:false,showOutlineOnly:false},{show:false}));",directory/'pcb.pdf')
        record['exportsComplete']=True
    except Exception as error:
        record['error']=str(error)
        raise
    finally:
        try:
            record['closed']=cli('session','close','--session',session)
        finally:
            (directory/'native-receipt.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),'utf8')
    return record


def audit_exports(directory, drawings=False, group_path=None):
    """Check stored native evidence without opening a session or modifying the board."""
    names = ('schematic.enet', 'pcb.enet', 'schematic-erc.json', 'pcb-drc.json', 'gerber.zip', 'native-receipt.json')
    if drawings:
        names += ('schematic.pdf','pcb.pdf')
    missing = [name for name in names if not (directory / name).is_file()]
    if missing:
        return {'status': 'missing_native_evidence', 'missing': missing}, 2
    try:
        receipt = json.loads((directory / 'native-receipt.json').read_text('utf-8-sig'))
        erc = json.loads((directory / 'schematic-erc.json').read_text('utf-8-sig'))
        drc = json.loads((directory / 'pcb-drc.json').read_text('utf-8-sig'))
        if not isinstance(erc, list) or not isinstance(drc, dict) or not isinstance(receipt, dict):
            raise ValueError('Unexpected ERC, DRC or receipt format')
        if receipt.get('exportsComplete') is not True:
            raise ValueError('The receipt does not confirm a complete collection')
        outputs = [('schematic','schematic.enet'),('pcb','pcb.enet'),('gerber','gerber.zip')]
        if drawings:
            outputs += [('schematicDrawing','schematic.pdf'),('pcbDrawing','pcb.pdf')]
        for key, name in outputs:
            recorded = receipt['outputs'][key]
            data = (directory / name).read_bytes()
            if name.endswith('.pdf') and not data.startswith(b'%PDF-'):
                raise ValueError(f'Invalid PDF signature: {name}')
            if recorded['file'] != name or recorded['sha256'] != hashlib.sha256(data).hexdigest() or recorded['bytes'] != len(data):
                raise ValueError(f'File differs from its native export receipt: {name}')
        summary = {key: drc[key] for key in ('state','totalCount','failedItems')}
        if receipt['schematicIssueCount'] != len(erc) or receipt['pcbDrc'] != summary:
            raise ValueError('ERC or DRC data differ from the native collection receipt')
        if any(type(summary[key]) is not int or summary[key] < 0 for key in ('totalCount','failedItems')):
            raise ValueError('Unreadable native DRC counts')
        try:
            nets = compare(directory / 'schematic.enet', directory / 'pcb.enet', group_path=group_path)
        except (ValueError, csv.Error) as error:
            nets = {'status': 'review', 'reason': str(error)}
        result = {'erc_entries':len(erc), 'pcb_drc':summary, 'net_comparison':nets,
                  'scope':'Selected native pages, ERC, DRC and ENET. Check circuit function and actual CAM separately.'}
        if isinstance(drc.get('violations'),list):
            result['drc_by_type']=dict(Counter(str(v.get('errorType','unspecified'))
                                                for v in drc['violations'] if isinstance(v,dict)))
        if drawings:
            result['drawing_files_checked']=['schematic.pdf','pcb.pdf']
        if erc or summary['state'] == 'failed' or summary['totalCount'] or summary['failedItems'] or nets['status'] == 'different':
            return {**result, 'status':'native_findings'}, 1
        if summary['state'] != 'passed' or nets['status'] != 'match' or not nets['schematic_nets'] or not nets['pcb_nets']:
            return {**result, 'status':'review'}, 2
        return {**result, 'status':'native_files_checked'}, 0
    except (OSError, KeyError, TypeError, ValueError) as error:
        return {'status':'review', 'reason':str(error)}, 2


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='task',required=True)
    sub.add_parser('init',help='Create an empty local project and leave its isolated session open').add_argument('empty_directory',type=Path)
    sub.add_parser('open',help='Open an existing .eprj3 in its own hidden session').add_argument('project',type=Path)
    call=sub.add_parser('run',help='Run a JavaScript file on a checked, active document');call.add_argument('session');call.add_argument('document');call.add_argument('js',type=Path);call.add_argument('--args-file',type=Path);call.add_argument('--timeout',type=int,default=80)
    cls=sub.add_parser('close',help='Close the specified session previously opened by this tool');cls.add_argument('session')
    check=sub.add_parser('audit',help='Check an existing export directory offline and report missing evidence or native findings')
    check.add_argument('directory',type=Path)
    check.add_argument('--drawings',action='store_true',help='Require both native PDF files and match them to the export receipt')
    check.add_argument('--groups',type=Path,help='Check both ENET exports against an independent ref,pin,group CSV')
    exp=sub.add_parser('export',help='Reopen a native project and collect independent ENET, checks and Gerber');exp.add_argument('project',type=Path);exp.add_argument('sheet_uuid');exp.add_argument('pcb_uuid');exp.add_argument('output',type=Path)
    exp.add_argument('--drawings',action='store_true',help='Also export the selected schematic and board as native PDF drawings')
    args=parser.parse_args()
    if args.task=='audit':
        result, status = audit_exports(args.directory,args.drawings,args.groups)
        print(json.dumps(result,ensure_ascii=True,indent=2))
        return status
    if args.task=='init': result=open_project(create_project(args.empty_directory))
    elif args.task=='open': result=open_project(args.project)
    elif args.task=='run':
        selected=focus(args.session,args.document)
        payload=json.loads(args.args_file.read_text('utf-8-sig')) if args.args_file else None
        result={'document':selected,'value':invoke(args.session,args.js.read_text('utf-8-sig'),payload,args.timeout)}
    elif args.task=='close': result=cli('session','close','--session',args.session)
    else: result=checked_exports(args.project,args.sheet_uuid,args.pcb_uuid,args.output,args.drawings)
    print(json.dumps(result,ensure_ascii=True,indent=2))


if __name__=='__main__':
    raise SystemExit(main())
