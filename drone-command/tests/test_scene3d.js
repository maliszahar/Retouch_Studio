const assert=require('assert');
const fs=require('fs');
const vm=require('vm');
const path=require('path');
const THREE=require('../vendor/three.min.js');
let renderer;
class MockRenderer{
 constructor({canvas}){this.domElement=canvas;renderer=this;this.calls=0}
 setPixelRatio(){}
 setSize(w,h){this.domElement.width=w;this.domElement.height=h}
 render(scene,camera){this.scene=scene;this.camera=camera;this.calls++}
}
const T={...THREE,WebGLRenderer:MockRenderer};
let surface;
const container={insertBefore(el){surface=el},getBoundingClientRect:()=>({left:10,top:20})};
const canvas={parentElement:container,width:1100,height:650,getBoundingClientRect:()=>({left:20,top:30,width:550,height:325})};
const document={createElement(){return {style:{},events:{},setAttribute(){},addEventListener(k,cb){this.events[k]=cb},remove(){this.removed=true}}}};
const outline=require('../assets/donetsk-play-boundary.json');
const boundaryContext={window:{}};vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../assets/donetsk-boundary.js'),'utf8'),boundaryContext);assert.equal(JSON.stringify(boundaryContext.window.DONETSK_BOUNDARY),JSON.stringify(outline),'browser outline matches source boundary');
const html=fs.readFileSync(path.join(__dirname,'../index.html'),'utf8');assert(html.indexOf('assets/donetsk-boundary.js')<html.indexOf('scene3d.js'),'boundary is available when scene initializes');
const geography=require('../assets/donetsk-geography.json');
const window={THREE:T,DONETSK_BOUNDARY:outline,DONETSK_GEO:geography};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../scene3d.js'),'utf8'),{window,document,console,Map,Math});
const unit={id:'u1',type:'scout',variant:1,team:'ally',x:400,y:250,hp:100,facing:0};
const data={W:2200,H:1300,zoom:3,camX:125,camY:80,map:'donetsk',terrainImage:{src:'terrain',complete:true,naturalWidth:2200},bases:[{team:'ally',x:300,y:300,hp:1000}],hangars:[{construction_id:'h1',team:'ally',x:500,y:400,hp:400}],units:[unit],time:5};
// An exact cell must reproduce the actual ETOPO10 grid in meters.
const geo=geography,proj=geo.projection,elevation=geo.elevation,row=6,col=5;
const lon=elevation.west+col*elevation.step,lat=elevation.north-row*elevation.step;
const wx=proj.left+(lon-proj.lonMin)*(proj.right-proj.left)/(proj.lonMax-proj.lonMin),wy=proj.top+(proj.latMax-lat)*(proj.bottom-proj.top)/(proj.latMax-proj.latMin);
assert(Math.abs(window.DroneScene3D.sampleElevation(wx,wy)-elevation.values[row][col])<1e-8,'real elevation cells are preserved');
assert(geo.roads.length>0&&geo.rivers.length>0&&geo.trees.length>0,'map includes sourced roads and river plus illustrated trees');
assert.equal(window.DroneScene3D.render(canvas,data),true);
assert.equal(renderer.calls,1);assert.equal(surface.style.left,'10px');assert.equal(surface.style.top,'10px');
let terrain=renderer.scene.children.find(x=>x.userData.terrain),geometry=terrain.geometry,coords=geometry.attributes.position;
assert(renderer.scene.children.some(x=>x.userData.forest&&x.count===geo.trees.length),'3D trees are instanced');assert(geometry.userData.contoured,'Donetsk terrain is an actual boundary-shaped mesh');assert(geometry.attributes.color&&geometry.attributes.uv,'relief has shaded vertex colors and map texture coordinates');
let minZ=Infinity,maxZ=-Infinity,minX=Infinity,maxX=-Infinity;for(let i=0;i<coords.count;i++){minZ=Math.min(minZ,coords.getZ(i));maxZ=Math.max(maxZ,coords.getZ(i));minX=Math.min(minX,coords.getX(i));maxX=Math.max(maxX,coords.getX(i))}assert(maxZ-minZ>15,'terrain is raised and uneven');assert(minX> -data.W/2+500&&maxX<data.W/2-400,'mesh does not span the rectangular field');
let indices=geometry.index,area=0;for(let i=0;i<indices.count;i+=3){const a=indices.getX(i),b=indices.getX(i+1),c=indices.getX(i+2);const cross=(coords.getX(b)-coords.getX(a))*(coords.getY(c)-coords.getY(a))-(coords.getY(b)-coords.getY(a))*(coords.getX(c)-coords.getX(a));assert(cross>=-1e-6,'triangles face the camera');area+=cross/2}
let polygonArea=0;for(let i=1;i<outline.length;i++)polygonArea+=outline[i-1][0]*outline[i][1]-outline[i][0]*outline[i-1][1];polygonArea=Math.abs(polygonArea/2);assert(Math.abs(area-polygonArea)/polygonArea<.002,'mesh covers geographic contour without a rectangular fill');

assert.deepEqual([surface.width,surface.height],[1100,650]);
assert.equal(renderer.scene.children.filter(x=>x.type==='Group').length,3,'base, hangar, and drone are 3D groups');
const drone=renderer.scene.children.find(x=>x.type==='Group'&&x.position.x===unit.x-data.W/2);
assert(drone&&drone.children.length>3,'drone is an assembly of actual meshes');
assert(drone.userData.attackDrone,'strike drone uses its dedicated 3D model');assert.equal(drone.userData.rotors.length,4,'strike drone has four rotors');assert(drone.userData.rotors.every(r=>r.userData.verticalRotor&&r.children.length===4),'each rotor has a motor, hub and two blades');
const inspect=window.DroneScene3D.createAttackDrone();assert(inspect.userData.attackDrone&&inspect.userData.rotors.length===4,'viewer gets the same attack model');
renderer.camera.updateMatrixWorld(true);
const p=new THREE.Vector3(unit.x-data.W/2,data.H/2-unit.y,0).project(renderer.camera);
assert(Math.abs((p.x+1)/2-(unit.x-data.camX)*data.zoom/data.W)<1e-6,'3D and pointer coordinates align horizontally');
assert(Math.abs((1-p.y)/2-(unit.y-data.camY)*data.zoom/data.H)<1e-6,'3D and pointer coordinates align vertically');
unit.x+=50;data.units=[];window.DroneScene3D.render(canvas,data);assert.equal(renderer.scene.children.filter(x=>x.type==='Group').length,2,'removed units are cleaned up');
let previousCount=coords.count;data.quality='low';window.DroneScene3D.render(canvas,data);terrain=renderer.scene.children.find(x=>x.userData.terrain);assert(terrain.geometry.attributes.position.count<previousCount,'low-quality terrain uses fewer vertices');
let prevented=false;surface.events.webglcontextlost({preventDefault(){prevented=true}});assert(prevented);assert.equal(window.DroneScene3D.render(canvas,data),false,'context loss safely restores 2D fallback');assert.equal(surface.style.display,'none');
const fallback={window:{},document,console};vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../scene3d.js'),'utf8'),fallback);assert.equal(fallback.window.DroneScene3D.render(canvas,data),false,'missing WebGL library falls back to 2D');
console.log('Contour-shaped 3D terrain, relief, quality, projection and 2D fallback: OK');
