"""Build a local EasyEDA Pro two-layer passive board from a designer's JSON plan.

The designer supplies every circuit connection, package pad, placement, trace, via
and legend. Exports and clearance checks are done by reopening the resulting board.
"""
import argparse
from itertools import pairwise
import json
import math
from pathlib import Path
import re
import tempfile
import time
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile, ZIP_DEFLATED


def compact(x):
    return json.dumps(x, ensure_ascii=False, separators=(",",":"), allow_nan=False)


def mil(mm):
    return round(float(mm)/0.0254,7)


class Document:
    def __init__(self, kind, name, uid, meta, canvas=None):
        self.kind, self.name, self.id = kind, name, uid
        stamp = int(time.time()*1000)
        self.rows = [({"type":"DOCHEAD"},dict(docType=kind,uuid=uid,client="local-plan",
                    editVersion="4.1.93",version=str(stamp),updateTime=stamp,user={}))]
        if canvas is not None:
            self.add("CANVAS",canvas,"CANVAS")
        self.add("META",dict(title=name,**meta),"META")

    def add(self, kind, value, uid=None):
        number = len(self.rows)+1
        uid = uid or "e"+str(number)
        self.rows.append((dict(type=kind,id=uid,ticket=number),value))
        return uid

    def encoded(self):
        return "".join(compact(h)+"||"+compact(v)+"|\n" for h,v in self.rows)


def attr(doc,parent,key,value,x=None,y=None,visible=False,part="",align="LEFT_BOTTOM"):
    doc.add("ATTR",dict(partId=part,groupId="",locked=False,zIndex=len(doc.rows),parentId=parent,
            key=key,value=value,keyVisible=False,valueVisible=visible,x=x,y=y,rotation=0,
            color="#344b53",fontFamily="Arial",fontSize=8,align=align))


def poly(doc,points):
    doc.add("POLY",dict(partId="G$1",groupId="",locked=False,zIndex=1,
            points=[dict(x=x,y=y) for x,y in points],closed=False,strokeColor="#793a30",
            strokeWidth=1.5,strokeStyle="SOLID",fillStyle="NONE"))


def make_symbol(doc, style, numbers):
    doc.add("PART",{"title":"G$1"},"G$1")
    if style in ("resistor","capacitor"):
        if len(numbers)!=2:
            raise ValueError(f"{style} expects two numbered terminals")
        points=[(-20,0,0),(20,0,180)]
        if style=="resistor":
            poly(doc,[(-10,-4),(10,-4),(10,4),(-10,4),(-10,-4)])
        else:
            for x,end in ((-10,-3),(10,3)):
                poly(doc,[(x,0),(end,0)])
                poly(doc,[(end,-7),(end,7)])
    elif style=="connector":
        points=[(-20,10*i,0) for i in range(len(numbers))]
        top=(len(numbers)-1)*10+5
        poly(doc,[(-10,-5),(12,-5),(12,top),(-10,top),(-10,-5)])
    else:
        raise ValueError("Supported symbols: resistor, capacitor, connector")
    for num,(x,y,angle) in zip(numbers,points):
        pin=doc.add("PIN",dict(partId="G$1",groupId="",locked=False,zIndex=5,display=True,
                    x=x,y=y,length=10,rotation=angle,color="#793a30",pinShape="NONE"),"pin"+num)
        for key,value in (("Pin Name",num),("Pin Number",num),("Pin Type","Passive")):
            attr(doc,pin,key,value,part="G$1")
        if style=="connector":
            doc.add("TEXT",dict(partId="G$1",groupId="",locked=False,zIndex=4,x=0,y=y,
                    rotation=0,value=num,color="#63342f",fontFamily="Arial",fontSize=7,align="CENTER_MIDDLE"))
    return dict(zip(numbers,points))


def native_path(points):
    x,y=points[0]
    return [mil(x),mil(y),"L",*[mil(v) for point in points[1:] for v in point]]


def pcb_poly(doc,points,layer,width,mode="NORMAL"):
    doc.add("POLY",dict(groupId=0,partitionId=None,layerId=layer,locked=False,zIndex=6,
                        netName="",width=mil(width),path=native_path(points),polyType=mode,specialColor=None))


def pad(doc, prototype, number, x,y,w,h,drill,shape, mechanical=False):
    if min(w,h)<=0 or drill<0 or (not mechanical and drill>=min(w,h)):
        raise ValueError(f"Invalid land/drill dimensions: {number}")
    if shape not in ("RECT","ELLIPSE"):
        raise ValueError(f"Unsupported land shape: {shape}")
    obj=dict(prototype,groupId=0,netName="",layerId=12 if drill else 1,num=number,
             centerX=mil(x),centerY=mil(y),padAngle=0,padOffsetX=0,padOffsetY=0,relativeAngle=0,
             defaultPad=dict(padType=shape,width=0 if mechanical else mil(w),height=0 if mechanical else mil(h),radius=0),
             hole=dict(holeType="ROUND",width=mil(drill),height=mil(drill)),
             plated=bool(drill and not mechanical),topSolderExpansion=mil(.05),
             bottomSolderExpansion=mil(.05) if drill else 0)
    return doc.add("PAD",obj,"p"+number if number else None)


def make(plan,out):
    defaults=json.loads((Path(__file__).resolve().parents[1]/"assets/passive-native-defaults.json").read_text("utf8"))
    title=plan["name"]
    if not re.fullmatch(r"[\w-]{1,64}",title) or title in (".",".."):
        raise ValueError("Choose a project name using letters, numbers, underscores or hyphens")
    documents=[]
    def uid(key):
        return uuid5(NAMESPACE_URL,"urn:easyeda-local-passive:"+title+":"+key).hex
    def document(kind,name,meta,canvas=None):
        doc=Document(kind,name,uid(kind+"/"+name),meta,canvas)
        documents.append(doc)
        return doc
    def settings(doc,kind):
        for key,ident,obj in defaults["settings"][kind]:
            doc.add(key,obj,ident)
    xy0={"originX":0,"originY":0}
    board=document("BOARD",title,{"zIndex":1})
    sch=document("SCH",title,dict(board=board.id,source="",zIndex=1))
    sheet=document("SCH_PAGE","P1",dict(schematic=sch.id,source="",zIndex=1),xy0)
    pcb=document("PCB",title,dict(board=board.id,parent="",source="",zIndex=1),defaults["canvases"]["PCB"])
    settings(pcb,"PCB")
    lib={}
    for name,k in plan["packages"].items():
        nums=[str(p[0]) for p in k["pads"]]
        if not nums or len(set(nums))!=len(nums) or "" in nums:
            raise ValueError(f"Missing or duplicate pad number in {name}")
        sym=document("SYMBOL",name,dict(tags=[],docType=2,source=""),xy0)
        anchors=make_symbol(sym,k["symbol"],nums)
        fp=document("FOOTPRINT",name,dict(tags=[],source=""),defaults["canvases"]["FOOTPRINT"])
        settings(fp,"FOOTPRINT")
        for num,fields in zip(nums,k["pads"]):
            pad(fp,defaults["pad"],num,*fields[1:])
        for line in k.get("silk",[]):
            pcb_poly(fp,line,3,.15)
        lib[name]=(sym,fp,anchors)
    devices={}
    terminals={}
    nets=set()
    refs=set()
    for instance_number,c in enumerate(plan["parts"],1):
        ref=c["ref"]
        if ref in refs or not re.fullmatch(r"[A-Za-z]+[0-9]+",ref):
            raise ValueError(f"Invalid or duplicate reference: {ref}")
        refs.add(ref)
        package=c["package"]
        sym,fp,anchors=lib[package]
        if set(c["nets"])!=set(anchors) or any(not n for n in c["nets"].values()):
            raise ValueError(f"Specify every numbered pad and net on {ref}")
        value,mpn=c["value"],c.get("mpn","")
        key=(package,value,mpn)
        if key not in devices:
            attrs={"Symbol":sym.id,"Footprint":fp.id,"Name":value,"Value":value,
                   "Designator":re.sub(r"\d+$","?",ref),"Add into BOM":"yes","Convert to PCB":"yes"}
            if mpn:
                attrs["Manufacturer Part"]=mpn
            devices[key]=document("DEVICE",package+"_"+value+"_"+mpn,dict(tags=[],source="",images=[],attributes=attrs))
        dev=devices[key]
        identity=uid("part/"+ref)
        link=compact(dict(name=dev.name,source="",uuid=dev.id))
        sx,sy=c["sch"]
        if sx%5 or sy%5:
            raise ValueError(f"Place {ref} on the native 5-unit schematic grid")
        sid=sheet.add("COMPONENT",dict(partId="G$1",groupId="",locked=False,zIndex=3,
                x=sx,y=sy,rotation=0,isMirror=False,attrs={"Unique ID":identity,"DeviceName":link}),uid("s/"+ref))
        attributes={"Symbol":sym.id,"Device":dev.id,"Footprint":fp.id,"Unique ID":identity,
                    "Designator":ref,"Name":value,"Value":value}
        for key,val in attributes.items():
            attr(sheet,sid,key,val,sx,sy-(15 if key=="Designator" else 5),key in ("Designator","Name"),align="LEFT_BOTTOM")
        bx,by=c["at"]
        angle=c.get("angle",0)
        bid=pcb.add("COMPONENT",dict(layerId=1,groupId="",locked=False,zIndex=5,partitionId=None,
                x=mil(bx),y=mil(by),angle=angle,specialColor=None,footprintPrimitives=False,pinSwap=False,
                attrs={"Unique ID":identity,"Designator":ref,"FootprintName":fp.id,
                       "Channel ID":f"$1I{instance_number}","DeviceName":link}),uid("p/"+ref))
        tx,ty=c["ref_at"]
        for key,val in {**attributes,"FootprintName":fp.id}.items():
            if key!="Symbol":
                obj=dict(defaults["pcb_attr"],parentId=bid,key=key,value=val,x=mil(tx),y=mil(ty),
                         origin="LEFT_BOTTOM",fontSize=mil(.8),strokeWidth=mil(.13),angle=0,
                         keyVisible=False,valueVisible=key=="Designator")
                pcb.add("ATTR",obj)
        for p in plan["packages"][package]["pads"]:
            n=str(p[0]); net=c["nets"][n]; nets.add(net)
            dx,dy,side=anchors[n]
            px,py=sx+dx,sy+dy
            ex=px+(-20 if side==0 else 20)
            w=sheet.add("WIRE",dict(partId="",groupId="",locked=False,zIndex=1))
            sheet.add("LINE",dict(lineGroup=w,startX=px,startY=py,endX=ex,endY=py,
                      strokeColor="#257249",strokeWidth=1.4,strokeStyle="SOLID",fillStyle="NONE"))
            attr(sheet,w,"NET",net,ex,py,True,align="RIGHT_BOTTOM" if side==0 else "LEFT_BOTTOM")
            pcb.add("PAD_NET",dict(padNet=net,padLen=None,propagationDelay=None),compact(["PAD_NET",bid,n,"p"+n]))
            theta=math.radians(angle); x,y=p[1:3]
            terminals[ref+"."+n]=(net,[bx+x*math.cos(theta)-y*math.sin(theta),by+x*math.sin(theta)+y*math.cos(theta)],p[5])
    for net in ["",*sorted(nets)]:
        pcb.add("NET",dict(netType=None,specialColor=None,retLine=True,differentialName=None,
                          isPositiveNet=False,equalLengthGroupName=None),compact(["NET",net]))
    width,height=plan["size_mm"]
    if min(width,height)<=0:
        raise ValueError("Invalid board size")
    outline=[[0,0],[width,0],[width,height],[0,height],[0,0]]
    pcb.add("BOARD",{"path":[native_path(outline)]},"BOARD")
    pcb_poly(pcb,outline,11,.1,"BOARD_OUTLINE")
    for x,y,d in plan.get("holes",[]):
        pad(pcb,defaults["pad"],"",x,y,d,d,d,"ELLIPSE",True)
    for net,layer,width_mm,points in plan["routes"]:
        if net not in nets or layer not in (1,2) or width_mm<=0 or len(points)<2:
            raise ValueError(f"Invalid trace: {net}")
        coords=[]
        for p in points:
            if isinstance(p,str):
                if p not in terminals or terminals[p][0]!=net:
                    raise ValueError(f"Route {net} names a different or missing terminal: {p}")
                _,xy,drill=terminals[p]
                if layer==2 and not drill and not any(v[0]==net and math.dist(xy,v[1:3])<1e-6 for v in plan.get("vias",[])):
                    raise ValueError(f"Bottom trace {net} names top-only pad {p} without a plated connection")
                p=xy
            coords.append(p)
        for (x,y),(u,v) in pairwise(coords):
            if (x,y)==(u,v):
                raise ValueError(f"Zero length trace in {net}")
            pcb.add("LINE",dict(partitionId=None,groupId=0,layerId=layer,locked=False,netName=net,
                    startX=mil(x),startY=mil(y),endX=mil(u),endY=mil(v),width=mil(width_mm)))
    for net,x,y,hole,diameter in plan.get("vias",[]):
        if net not in nets or not 0<hole<diameter:
            raise ValueError("Invalid via")
        pcb.add("VIA",dict(partitionId=None,groupId=0,layerId=12,locked=False,netName=net,centerX=mil(x),
                          centerY=mil(y),holeDiameter=mil(hole),viaDiameter=mil(diameter),
                          viaType="NORMAL",topSolderExpansion=None,bottomSolderExpansion=None))
    for label,x,y,size in plan.get("legend",[]):
        pcb.add("STRING",dict(layerId=3,groupId=0,locked=False,partitionId=None,x=mil(x),y=mil(y),
                text=label,origin="LEFT_BOTTOM",fontFamily="Arial",fontSize=mil(size),strokeWidth=mil(.13),
                expansion=0,angle=0,reverse=False,mirror=False,specialColor=None))
    write_project(out,title,documents,board,sch,sheet,pcb)
    return dict(parts=len(refs),numbered_pads=len(terminals),nets=len(nets),sheet=sheet.id,pcb=pcb.id,
                index=str((out/title/(title+".eprj3")).resolve()),archive=str((out/(title+".epro2")).resolve()))


def write_project(out,title,docs,board,sch,sheet,pcb):
    if out.exists():
        raise FileExistsError(f"Use a fresh revision directory: {out}")
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        root=Path(tmp)/"ready"
        folder=root/title
        sub=folder/"sch"/"Schematic1"; sub.mkdir(parents=True)
        (folder/"pcb").mkdir()
        library="".join(d.encoded() for d in docs if d.kind in ("SYMBOL","FOOTPRINT","DEVICE"))
        (sub/"P1.esch2").write_text(library+sheet.encoded(),"utf8")
        (sub/"Schematic1.ecfg").write_text(sch.encoded(),"utf8")
        (folder/"pcb"/"PCB1.epcb2").write_text(library+pcb.encoded(),"utf8")
        profile={key:{} for key in ("boards","schematics","sheets","pcbs","panels","blockSymbols","simSchematics","simSheets")}
        def info(d):
            h=d.rows[0][1]
            return dict(uuid=d.id,source="",version=h["version"],updateTime=h["updateTime"])
        profile["boards"][board.id]=dict(uuid=board.id,title=title,zIndex=1)
        profile["schematics"][sch.id]=dict(**info(sch),name="Schematic1",board=board.id)
        profile["sheets"][sheet.id]=dict(**info(sheet),title="P1",schematic_uuid=sch.id,zIndex=1)
        profile["pcbs"][pcb.id]=dict(**info(pcb),title="PCB1",board=board.id,parent_uuid="")
        index=dict(name=title,owner_uuid="",creator_uuid="",archive=False,cbb_project=0,ticket=1,
                   g_ticket=1,default_sheet="",boards=[],pcb_count=1,format="folder",profile=profile,config={})
        (folder/(title+".eprj3")).write_text(compact(index),"utf8")
        with ZipFile(root/(title+".epro2"),"x",ZIP_DEFLATED) as archive:
            archive.writestr("project2.json",compact(dict(title=title,cbb_project=False,editorVersion="4.1.93")))
            archive.writestr(title+".epru","".join(d.encoded() for d in docs))
        root.rename(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan",type=Path)
    parser.add_argument("new_directory",type=Path)
    args=parser.parse_args()
    print(json.dumps(make(json.loads(args.plan.read_text("utf-8-sig")),args.new_directory),ensure_ascii=True,indent=2))
