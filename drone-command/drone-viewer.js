/* Independent inspect camera: does not alter the playable top-down hybrid view. */
(function(){
 'use strict';
 const get=id=>document.getElementById(id),dialog=get('drone3dDialog'),canvas=get('drone3dCanvas'),error=get('drone3dError');
 let renderer,scene,camera,drone,frame=0,yaw=.85,pitch=.55,distance=105,drag=null;
 function draw(){
  if(!dialog.open||!renderer)return;
  const r=canvas.getBoundingClientRect(),w=Math.max(1,Math.round(r.width)),h=Math.max(1,Math.round(r.height));
  if(canvas.width!==w||canvas.height!==h){renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix()}
  camera.position.set(distance*Math.cos(pitch)*Math.cos(yaw),distance*Math.cos(pitch)*Math.sin(yaw),distance*Math.sin(pitch));camera.lookAt(0,0,7);
  renderer.render(scene,camera);
 }
 function animate(time){
  frame=0;if(!dialog.open)return;
  if(drone&&!(window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches))for(const [i,rotor] of drone.userData.rotors.entries())rotor.rotation.z=time*.004*(i%2?1:-1);
  draw();frame=requestAnimationFrame(animate);
 }
 function open(){
  if(!dialog.open)dialog.showModal();error.hidden=true;
  try{
   if(!renderer){
    const T=window.THREE;if(!T||!window.DroneScene3D)throw Error('WebGL недоступний');
    renderer=new T.WebGLRenderer({canvas,antialias:true});renderer.setPixelRatio(1);renderer.outputColorSpace=T.SRGBColorSpace;
    scene=new T.Scene();scene.background=new T.Color('#15231c');camera=new T.PerspectiveCamera(40,1,.1,1000);camera.up.set(0,0,1);
    scene.add(new T.HemisphereLight(0xd7eddf,0x384034,2));const light=new T.DirectionalLight(0xffffff,2);light.position.set(30,-50,80);scene.add(light);
    drone=window.DroneScene3D.createAttackDrone();scene.add(drone);
    canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();error.hidden=false;error.textContent='3D втрачено: закрийте вікно й перезавантажте сторінку.'});
   }
   if(!frame)frame=requestAnimationFrame(animate);
  }catch(e){renderer=null;error.hidden=false;error.textContent='Не вдалося відкрити 3D. Перевірте підтримку WebGL у браузері.'}
 }
 get('inspectAttackDrone').addEventListener('click',open);
 get('drone3dReset').addEventListener('click',()=>{yaw=.85;pitch=.55;distance=105;draw()});
 get('drone3dMinus').addEventListener('click',()=>{distance=Math.min(180,distance*1.2);draw()});
 get('drone3dPlus').addEventListener('click',()=>{distance=Math.max(50,distance/1.2);draw()});
 canvas.addEventListener('pointerdown',e=>{drag={id:e.pointerId,x:e.clientX,y:e.clientY};canvas.setPointerCapture(e.pointerId)});
 canvas.addEventListener('pointermove',e=>{if(!drag||drag.id!==e.pointerId)return;yaw-=(e.clientX-drag.x)*.01;pitch=Math.max(-1.3,Math.min(1.45,pitch+(e.clientY-drag.y)*.01));drag.x=e.clientX;drag.y=e.clientY;draw()});
 for(const event of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(event,e=>{if(drag&&drag.id===e.pointerId)drag=null});
 canvas.addEventListener('wheel',e=>{e.preventDefault();distance=Math.max(50,Math.min(180,distance*(e.deltaY>0?1.12:1/1.12)));draw()},{passive:false});
 dialog.addEventListener('close',()=>{drag=null;if(frame)cancelAnimationFrame(frame);frame=0});window.addEventListener('resize',draw);
})();
