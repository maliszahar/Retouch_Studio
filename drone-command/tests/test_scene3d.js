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
const window={THREE:T};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../scene3d.js'),'utf8'),{window,document,console,Map,Math});
const unit={id:'u1',type:'scout',variant:1,team:'ally',x:400,y:250,hp:100,facing:0};
const data={W:1100,H:650,zoom:2,camX:125,camY:80,map:'donetsk',terrainImage:{src:'terrain',complete:true,naturalWidth:2200},bases:[{team:'ally',x:300,y:300,hp:1000}],hangars:[{construction_id:'h1',team:'ally',x:500,y:400,hp:400}],units:[unit],time:5};
assert.equal(window.DroneScene3D.render(canvas,data),true);
assert.equal(renderer.calls,1);assert.equal(surface.style.left,'10px');assert.equal(surface.style.top,'10px');
assert.deepEqual([surface.width,surface.height],[1100,650]);
assert.equal(renderer.scene.children.filter(x=>x.type==='Group').length,3,'base, hangar, and drone are 3D groups');
const drone=renderer.scene.children.find(x=>x.type==='Group'&&x.position.x===unit.x-data.W/2);
assert(drone&&drone.children.length>3,'drone is an assembly of actual meshes');
renderer.camera.updateMatrixWorld(true);
const p=new THREE.Vector3(unit.x-data.W/2,data.H/2-unit.y,0).project(renderer.camera);
assert(Math.abs((p.x+1)/2-(unit.x-data.camX)*data.zoom/data.W)<1e-6,'3D and pointer coordinates align horizontally');
assert(Math.abs((1-p.y)/2-(unit.y-data.camY)*data.zoom/data.H)<1e-6,'3D and pointer coordinates align vertically');
unit.x+=50;data.units=[];window.DroneScene3D.render(canvas,data);assert.equal(renderer.scene.children.filter(x=>x.type==='Group').length,2,'removed units are cleaned up');
let prevented=false;surface.events.webglcontextlost({preventDefault(){prevented=true}});assert(prevented);assert.equal(window.DroneScene3D.render(canvas,data),false,'context loss safely restores 2D fallback');assert.equal(surface.style.display,'none');
const fallback={window:{},document,console};vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../scene3d.js'),'utf8'),fallback);assert.equal(fallback.window.DroneScene3D.render(canvas,data),false,'missing WebGL library falls back to 2D');
console.log('3D scene creation, aligned projection, model cleanup and 2D fallback: OK');
