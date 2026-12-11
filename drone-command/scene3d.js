/* Experimental 3D view for the existing authoritative simulation.
   Rendering only: game rules and LAN messages remain in game.js/server.py. */
(function () {
 'use strict';
 let state=null,failed=false;
 // ETOPO10 is a coarse (10 arc-minute) grid derived from NOAA ETOPO1.
 // Bilinear interpolation smooths the data; the displayed height is scaled for the game.
 function sampleElevation(x,y){
  const geo=window.DONETSK_GEO;if(!geo||!geo.elevation)return null;
  const p=geo.projection,e=geo.elevation,rows=e.values,lon=p.lonMin+(x-p.left)*(p.lonMax-p.lonMin)/(p.right-p.left),lat=p.latMax-(y-p.top)*(p.latMax-p.latMin)/(p.bottom-p.top);
  const fx=Math.max(0,Math.min(rows[0].length-1,(lon-e.west)/e.step)),fy=Math.max(0,Math.min(rows.length-1,(e.north-lat)/e.step));
  const ix=Math.floor(fx),iy=Math.floor(fy),jx=Math.min(ix+1,rows[0].length-1),jy=Math.min(iy+1,rows.length-1),tx=fx-ix,ty=fy-iy;
  return (rows[iy][ix]*(1-tx)+rows[iy][jx]*tx)*(1-ty)+(rows[jy][ix]*(1-tx)+rows[jy][jx]*tx)*ty;
 }
 function heightAt(x,y,map){const elevation=map==='donetsk'?sampleElevation(x,y):null;if(elevation!==null)return elevation*.12;return 5*Math.sin(x/170)*Math.cos(y/130)+3*Math.sin((x+y)/95)}
 function init(canvas){
  if(!window.THREE||!canvas.parentElement)return null;
  const T=window.THREE, surface=document.createElement('canvas');
  surface.id='scene3d';surface.setAttribute('aria-hidden','true');canvas.parentElement.insertBefore(surface,canvas);
  try{
   const renderer=new T.WebGLRenderer({canvas:surface,antialias:true,alpha:false,powerPreference:'high-performance'});
   renderer.setPixelRatio(1);renderer.outputColorSpace=T.SRGBColorSpace;
   const scene=new T.Scene(),camera=new T.OrthographicCamera(-1,1,1,-1,1,10000);
   camera.up.set(0,1,0);scene.background=new T.Color('#a9a58e');
   scene.add(new T.AmbientLight(0xffffff,1.05));const sun=new T.DirectionalLight(0xffffff,1.25);sun.position.set(-700,400,1000);scene.add(sun);
   surface.addEventListener('webglcontextlost',e=>{e.preventDefault();failed=true;surface.style.display='none'});
   return {T,surface,renderer,scene,camera,terrain:null,terrainKey:'',objects:new Map(),textures:new Map()};
  }catch(err){surface.remove();console.warn('3D unavailable; using 2D view.',err);return null}
 }
 function clearObject(s,obj){s.scene.remove(obj);obj.traverse(node=>{if(node.geometry)node.geometry.dispose();if(node.material){for(const mat of (Array.isArray(node.material)?node.material:[node.material]))mat.dispose()}})}
 function textureFor(s,img,overlay){
  if(!img||!img.complete||!img.naturalWidth)return null;
  const hasOverlay=!!(overlay&&overlay.complete&&overlay.naturalWidth),key=img.src+(hasOverlay?'|'+overlay.src:'');
  if(!s.textures.has(key)){
   let source=img;if(hasOverlay){source=document.createElement('canvas');source.width=img.naturalWidth;source.height=img.naturalHeight;const c=source.getContext('2d');c.drawImage(img,0,0);c.drawImage(overlay,0,0,source.width,source.height)}
   const tex=new s.T.Texture(source);tex.name=key;tex.colorSpace=s.T.SRGBColorSpace;tex.needsUpdate=true;s.textures.set(key,tex)
  }return s.textures.get(key)
 }
 // Triangulate the actual outline first, then subdivide triangles for relief.  This
 // avoids a rectangular ground mesh and keeps terrain within the supplied boundary.
 function boundaryTerrain(T,data){
  const raw=window.DONETSK_BOUNDARY;if(!Array.isArray(raw)||raw.length<4)return null;
  const contour=raw.slice(0,-1).map(([x,y])=>new T.Vector2(x,y)),faces=T.ShapeUtils.triangulateShape(contour,[]);
  if(!faces.length)return null;
  const positions=[],uvs=[],colors=[],indices=[],known=new Map(),maxEdge=data.quality==='low'?80:data.quality==='medium'?60:45;
  function vertex(p){
   const key=p.x.toFixed(4)+','+p.y.toFixed(4);if(known.has(key))return known.get(key);
   const h=heightAt(p.x,p.y,data.map),n=positions.length/3;known.set(key,n);positions.push(p.x-data.W/2,data.H/2-p.y,h);uvs.push(p.x/data.W,1-p.y/data.H);
   const v=Math.max(0,Math.min(1,(h+5)/45));colors.push(.84+v*.16,.88+v*.12,.81+v*.17);return n;
  }
  function midpoint(a,b){return {x:(a.x+b.x)/2,y:(a.y+b.y)/2}}
  function add(a,b,c,depth){
   const ab=Math.hypot(a.x-b.x,a.y-b.y),bc=Math.hypot(b.x-c.x,b.y-c.y),ca=Math.hypot(c.x-a.x,c.y-a.y);
   if(depth<8&&Math.max(ab,bc,ca)>maxEdge){const m=midpoint(a,b),n=midpoint(b,c),o=midpoint(c,a);add(a,m,o,depth+1);add(m,b,n,depth+1);add(o,n,c,depth+1);add(m,n,o,depth+1);return}
   const ai=vertex(a),bi=vertex(b),ci=vertex(c),cross=(b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);
   if(cross>0)indices.push(ai,ci,bi);else indices.push(ai,bi,ci);
  }
  for(const [a,b,c] of faces)add(contour[a],contour[b],contour[c],0);
  const geometry=new T.BufferGeometry();geometry.setAttribute('position',new T.Float32BufferAttribute(positions,3));geometry.setAttribute('uv',new T.Float32BufferAttribute(uvs,2));geometry.setAttribute('color',new T.Float32BufferAttribute(colors,3));geometry.setIndex(indices);geometry.computeVertexNormals();geometry.userData.contoured=true;return geometry;
 }
 function makeTerrain(s,data){
  const T=s.T;if(s.terrain)clearObject(s,s.terrain);
  let geometry=data.map==='donetsk'?boundaryTerrain(T,data):null;
  if(!geometry){geometry=new T.PlaneGeometry(data.W,data.H,64,40);const a=geometry.attributes.position;for(let i=0;i<a.count;i++)a.setZ(i,heightAt(a.getX(i)+data.W/2,data.H/2-a.getY(i),data.map));geometry.computeVertexNormals()}
  const tex=textureFor(s,data.terrainImage,data.map==='donetsk'?data.transportImage:null),material=new T.MeshLambertMaterial({color:0xffffff,map:tex,transparent:true,vertexColors:!!geometry.attributes.color});
  s.terrain=new T.Mesh(geometry,material);s.terrain.userData.terrain=true;s.scene.add(s.terrain);s.terrainKey=data.map+':'+data.W+':'+data.H+':'+(tex?tex.name:'')+':'+(data.quality||'high');
  if(s.forest){clearObject(s,s.forest);s.forest=null}
  const trees=data.map==='donetsk'&&window.DONETSK_GEO?window.DONETSK_GEO.trees:[];
  if(trees.length){const geo=new T.ConeGeometry(4,13,6);geo.rotateX(Math.PI/2);const material=new T.MeshLambertMaterial({color:'#405a3b'}),forest=new T.InstancedMesh(geo,material,trees.length),matrix=new T.Matrix4();trees.forEach(([x,y,scale],i)=>{matrix.makeScale(scale,scale,scale);matrix.setPosition(x-data.W/2,data.H/2-y,heightAt(x,y,data.map)+6*scale);forest.setMatrixAt(i,matrix)});forest.instanceMatrix.needsUpdate=true;forest.userData.forest=true;s.forest=forest;s.scene.add(forest)}
 }
 function box(T,parent,w,h,d,color,x=0,y=0,z=0){const part=new T.Mesh(new T.BoxGeometry(w,h,d),new T.MeshLambertMaterial({color}));part.position.set(x,y,z);parent.add(part);return part}
 function cylinder(T,parent,r,length,color,x,y,z){const mesh=new T.Mesh(new T.CylinderGeometry(r,r,length,12),new T.MeshLambertMaterial({color}));mesh.rotation.x=Math.PI/2;mesh.position.set(x,y,z);parent.add(mesh);return mesh}
 // Interpreted low-poly 3D model of the selected illustrated strike drone.
 // Coordinates: nose +X, aircraft right -Y, Z up.
 function attackDrone(T,showFlag=true){
  const g=new T.Group();g.userData.rotors=[];g.userData.attackDrone=true;g.userData.reference='attack-3d-choice.png';
  function plate(points,z,depth,color){const shape=new T.Shape();shape.moveTo(...points[0]);for(const p of points.slice(1))shape.lineTo(...p);shape.closePath();const mesh=new T.Mesh(new T.ExtrudeGeometry(shape,{depth,bevelEnabled:true,bevelThickness:.7,bevelSize:.7,bevelSegments:1}),new T.MeshLambertMaterial({color}));mesh.position.z=z;g.add(mesh);return mesh}
  const hull=[[-20,-8],[-16,-12],[5,-12],[17,-9],[22,-5],[22,5],[17,9],[5,12],[-16,12],[-20,8]];
  plate(hull,5,7,'#4b5c46');
  plate([[-17,-7],[-13,-10],[6,-10],[17,-7],[20,-4],[20,4],[17,7],[6,10],[-13,10],[-17,7]],12,3,'#68775d');
  plate([[-15,-5],[-12,-7],[2,-7],[6,-5],[6,5],[2,7],[-12,7],[-15,5]],15,1,'#596951');
  box(T,g,8,9,1,'#354538',-8,0,17);box(T,g,4,6,1,'#202e26',-8,0,17.6);
  box(T,g,7,8,1,'#465743',10,0,17);box(T,g,4,5,1,'#77866b',10,0,17.6);
  for(const y of [-1,1]){
   box(T,g,22,1,1,'#89967c',-2,y*9,15.6);
   for(const x of [-14,4,15])cylinder(T,g,.65,.7,'#a8b39a',x,y*8,16);
   // Side marking is deliberately attached only to Ukrainian models.
   if(showFlag){box(T,g,7,.25,2,'#176cc9',-6,y*12.1,10.5);box(T,g,7,.25,2,'#f4ce30',-6,y*12.1,8.5)}
  }
  // Twin forward cameras, one above the other, face along the flight direction.
  box(T,g,6,9,9,'#344438',21,0,9);
  for(const z of [7,11]){const ring=cylinder(T,g,2.5,1.1,'#81917d',24.5,0,z);ring.rotation.set(0,0,Math.PI/2);const lens=cylinder(T,g,1.75,1.3,'#15292b',25.1,0,z);lens.rotation.set(0,0,Math.PI/2)}
  for(const x of [-1,1])for(const y of [-1,1]){
   const arm=box(T,g,22,6,4,'#52634d',x*16,y*13,7);arm.rotation.z=x*y*Math.atan2(12,15);
   const inset=box(T,g,14,3,1,'#728168',x*16,y*13,9.5);inset.rotation.z=x*y*Math.atan2(12,15);
   box(T,g,6,6,3,'#394b3d',x*25,y*20,6);
   const rotor=new T.Group();rotor.position.set(x*25,y*20,10);rotor.userData.verticalRotor=true;g.add(rotor);g.userData.rotors.push(rotor);
   cylinder(T,rotor,4,3,'#1f2c24',0,0,0);cylinder(T,rotor,2.3,2,'#64745d',0,0,2);
   for(let i=0;i<2;i++){const blade=box(T,rotor,17,2.4,.65,'#1c2924',7.5,0,3.5);blade.rotation.z=i*Math.PI;blade.position.set(Math.cos(i*Math.PI)*7.5,Math.sin(i*Math.PI)*7.5,3.5)}
  }
  cylinder(T,g,.7,6,'#1d2922',-14,-5,19);
  return g;
 }
 function model(s,kind,item,showFlag){
  const T=s.T;if(kind==='unit'&&item.type==='scout')return attackDrone(T,showFlag);const g=new T.Group();g.userData.rotors=[];
  if(kind==='base'){
   box(T,g,106,54,15,item.team==='ally'?'#a7aaa0':'#777973',0,0,8);
   box(T,g,94,43,4,item.team==='ally'?'#d1c8b6':'#a99a86',0,0,17);
   const dome=new T.Mesh(new T.SphereGeometry(21,20,10,0,Math.PI*2,0,Math.PI/2),new T.MeshLambertMaterial({color:'#536568'}));dome.rotation.x=Math.PI/2;dome.position.z=19;g.add(dome);
   for(const x of [-43,-30,-17,17,30,43])box(T,g,5,5,4,'#6d7773',x,-21,20);
  }else if(kind==='hangar'){
   box(T,g,46,70,11,'#596b5c',0,0,6);
   const roof=new T.Mesh(new T.CylinderGeometry(23,23,70,20,1,false,-Math.PI/2,Math.PI),new T.MeshLambertMaterial({color:'#8a9d8a',side:T.DoubleSide}));roof.scale.z=.48;roof.position.z=11;g.add(roof);
   box(T,g,28,3,5,'#28362c',0,-34,6);
  }else{
   const color=item.type==='medic'?'#d6ded0':item.type==='heavy'?'#485a4a':item.type==='bomber'?'#5a6057':item.type==='recon'?'#a0a99a':'#708772';
   if(item.type==='recon'||item.type==='bomber'){
    box(T,g,item.type==='bomber'?47:41,8,4,color,0,0,4);box(T,g,12,item.type==='bomber'?44:35,2,color,1,0,3);box(T,g,12,4,3,'#303c36',-17,0,6);
   }else{
    box(T,g,item.type==='heavy'?21:17,item.type==='heavy'?18:14,6,color,0,0,6);
    for(const y of [-14,14]){box(T,g,34,3,3,'#49594c',0,y,5);for(const x of [-16,16]){const motor=cylinder(T,g,5,3,'#25352c',x,y,7);g.userData.rotors.push(motor);box(T,motor,15,1,1,'#c0cdbd',0,0,2)}}
    if(item.type==='medic'){box(T,g,9,3,1,'#bd423a',0,0,9.2);box(T,g,3,9,1,'#bd423a',0,0,9.2)}
   }
   box(T,g,8,4,3,'#283d3b',10,0,9);
  }
  return g;
 }
 function updateObjects(s,data){
  const all=[...data.bases.map((o,i)=>({kind:'base',o,key:'base:'+o.team+':'+i})),...data.hangars.map((o,i)=>({kind:'hangar',o,key:'hangar:'+(o.construction_id||i)})),...data.units.map((o,i)=>({kind:'unit',o,key:'unit:'+(o.id||i)}))],live=new Set();
  for(const {kind,o,key} of all){live.add(key);let entry=s.objects.get(key);if(!entry){entry=model(s,kind,o,data.ukraineTeams?data.ukraineTeams.includes(o.team):o.team==='ally');s.objects.set(key,entry);s.scene.add(entry)}entry.position.set(o.x-data.W/2,data.H/2-o.y,heightAt(o.x,o.y,data.map)+(kind==='unit'?16:0));entry.rotation.z=kind==='unit'?-(o.facing||0):-(o.angle||0)*Math.PI/180;entry.visible=kind==='base'||o.hp>0;for(const rotor of entry.userData.rotors)if(rotor.userData.verticalRotor)rotor.rotation.z=data.time*8;else rotor.rotation.y=data.time*8}
  for(const [key,obj] of s.objects)if(!live.has(key)){clearObject(s,obj);s.objects.delete(key)}
 }
 window.DroneScene3D={
  sampleElevation,
  createAttackDrone(){return window.THREE?attackDrone(window.THREE):null},
  hide(){if(state)state.surface.style.display='none'},
  render(canvas,data){
   if(failed)return false;
   try{
    if(!state){state=init(canvas);if(!state){failed=true;return false}}
    const s=state,rect=canvas.getBoundingClientRect(),parent=canvas.parentElement.getBoundingClientRect();
    if(!rect.width||!rect.height||!canvas.width||!canvas.height){s.surface.style.display='none';return false}
    Object.assign(s.surface.style,{display:'block',left:(rect.left-parent.left)+'px',top:(rect.top-parent.top)+'px',width:rect.width+'px',height:rect.height+'px'});
    if(s.surface.width!==canvas.width||s.surface.height!==canvas.height)s.renderer.setSize(canvas.width,canvas.height,false);
    const tex=textureFor(s,data.terrainImage,data.map==='donetsk'?data.transportImage:null),key=data.map+':'+data.W+':'+data.H+':'+(tex?tex.name:'')+':'+(data.quality||'high');if(key!==s.terrainKey)makeTerrain(s,data);
    s.scene.background.set(data.map==='donetsk'?'#a9a58e':'#334333');
    const c=s.camera;c.left=-data.W/(2*data.zoom);c.right=-c.left;c.top=data.H/(2*data.zoom);c.bottom=-c.top;
    c.position.set(data.camX+data.W/(2*data.zoom)-data.W/2,data.H/2-(data.camY+data.H/(2*data.zoom)),4000);c.lookAt(c.position.x,c.position.y,0);c.updateProjectionMatrix();
    updateObjects(s,data);s.renderer.render(s.scene,c);return true;
   }catch(err){failed=true;if(state)state.surface.style.display='none';console.warn('3D view failed; using 2D view.',err);return false}
  }
 };
})();
