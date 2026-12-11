#!/usr/bin/env python3
"""Build compact, offline Donetsk layers from Natural Earth and ETOPO10.

Inputs are downloaded separately. Requires shapely. See README for provenance.
"""
import json, math, random, struct, subprocess, sys
from pathlib import Path
from shapely.geometry import shape

root=Path(__file__).resolve().parents[1]
if len(sys.argv)!=4: raise SystemExit('usage: build_geography.py ETOPO10.bin NE_roads.geojson NE_rivers.geojson')
poly=shape(json.loads((root/'assets/donetsk-boundary.geojson').read_text())['geometry'])
outline=json.loads((root/'assets/donetsk-play-boundary.json').read_text())
lon0,lat0,lon1,lat1=poly.bounds
left,right=min(p[0] for p in outline),max(p[0] for p in outline)
top,bottom=min(p[1] for p in outline),max(p[1] for p in outline)
def world(x,y):return [round(left+(x-lon0)*(right-left)/(lon1-lon0),1),round(top+(lat1-y)*(bottom-top)/(lat1-lat0),1)]
def clipped_lines(path):
 features=json.loads(Path(path).read_text())['features'];result=[]
 def add(g):
  if g.geom_type=='LineString' and len(g.coords)>1:result.append([world(x,y) for x,y,*_ in g.coords])
  elif hasattr(g,'geoms'):
   for child in g.geoms:add(child)
 for feature in features:
  geometry=feature.get('geometry')
  if not geometry:continue
  g=shape(geometry)
  if not g.is_empty and g.intersects(poly):add(g.intersection(poly).simplify(.001,preserve_topology=True))
 return result
west=math.floor(lon0*6);east=math.ceil(lon1*6);north=math.ceil(lat1*6);south=math.floor(lat0*6)
raw=Path(sys.argv[1]).read_bytes();expected=2161*1081*2
if len(raw)!=expected:raise SystemExit('wrong ETOPO10 byte size')
values=[[struct.unpack_from('<h',raw,2*((540-y)*2161+(1080+x)))[0] for x in range(west,east+1)] for y in range(north,south-1,-1)]
# Stylized tree instances follow the existing illustrated map texture; NOT real forest data.
rgb=subprocess.check_output(['convert',str(root/'assets/terrain-donetsk.png'),'-resize','220x130!','-depth','8','RGB:-'])
rng=random.Random(704);candidates=[]
fixed=[(900,900),(1200,430),(1050,250),(850,430),(800,700),(1350,700),(1100,1030),(1100,650),(1050,380),(1000,650),(1250,780),(950,980)]
from shapely.geometry import Point
for y in range(50,1250,15):
 for x in range(660,1530,15):
  px=x+rng.randrange(-5,6);py=y+rng.randrange(-5,6);lon=lon0+(px-left)*(lon1-lon0)/(right-left);lat=lat1-(py-top)*(lat1-lat0)/(bottom-top)
  if not poly.contains(Point(lon,lat)) or any(math.hypot(px-a,py-b)<90 for a,b in fixed):continue
  i=(int(py/10)*220+int(px/10))*3;r,g,b=rgb[i:i+3]
  if 22<g<90 and g>r*.94 and g>b*1.08 and rng.random()<.35:candidates.append([px,py,round(rng.uniform(.7,1.35),2)])
rng.shuffle(candidates)
geo={'projection':{'lonMin':lon0,'lonMax':lon1,'latMin':lat0,'latMax':lat1,'left':left,'right':right,'top':top,'bottom':bottom},'elevation':{'west':west/6,'north':north/6,'step':1/6,'values':values},'roads':clipped_lines(sys.argv[2]),'rivers':clipped_lines(sys.argv[3]),'trees':candidates[:450]}
out=root/'assets/donetsk-geography.json';out.write_text(json.dumps(geo,separators=(',',':'))+'\n')
(root/'assets/donetsk-geography.js').write_text('/* ETOPO10, Natural Earth, and illustrative trees; see GEODATA-SOURCES.md. */\nwindow.DONETSK_GEO='+json.dumps(geo,separators=(',',':'))+';\n')
print('elevation',len(values[0]),'x',len(values),'roads',len(geo['roads']),'rivers',len(geo['rivers']),'trees',len(geo['trees']))
# A small transparent overlay is reused by the 2D view and minimap.
def path_for(lines):
 return ' '.join('M '+str(line[0][0])+','+str(line[0][1])+' '+' '.join('L '+str(x)+','+str(y) for x,y in line[1:]) for line in lines if len(line)>1)
road=path_for(geo['roads']);river=path_for(geo['rivers'])
paint=(f"fill none stroke '#494739' stroke-width 5 path '{road}' "
       f"fill none stroke '#d0be90' stroke-width 2.5 path '{road}' "
       f"fill none stroke '#3e6972' stroke-width 7 path '{river}' "
       f"fill none stroke '#82afbf' stroke-width 4 path '{river}'")
subprocess.run(['convert','-size','2200x1300','xc:none','-draw',paint,str(root/'assets/donetsk-transport.png')],check=True)
