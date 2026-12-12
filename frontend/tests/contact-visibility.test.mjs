import test from "node:test";
import assert from "node:assert/strict";
import {contactRequest,contactScopeKey,selectContactLines} from "../app/domain/contact.ts";
import {selectShownStations} from "../app/domain/ground-station.ts";
import {buildContactGeometry} from "../app/domain/contact-geometry.ts";
const at="2026-12-11T12:00:00Z";
const station={id:1,name:"QA",enabled:true,latitude_deg:0,longitude_deg:0,altitude_m:0,min_elevation_deg:10,max_range_km:null,updated_at:at};
const frame={at,objects:[{id:2,runId:"a"}]};
const snapshot={at,stations:[station],satellites:[{id:2,state_time:at,position_ecef_km:{x_ecef_km:6871,y_ecef_km:0,z_ecef_km:0},source:{run_id:"a",is_mock:false},rejection:null}],contacts:[{station_id:1,satellite_id:2,visible:true,reason:"visible"}]};
test("contact requests include shown enabled stations only and do not depend on cone settings",()=>{
  const all=[station,{...station,id:3},{...station,id:4,enabled:false}];
  const shown=selectShownStations(all,true,[3]);
  assert.deepEqual(contactRequest(shown,frame),{station_ids:[1],satellite_ids:[2],at});
  assert.equal(contactScopeKey(selectShownStations(all,false,[]),frame,true),"");
  assert.equal(contactScopeKey(shown,frame,false),"");
  assert.notEqual(contactScopeKey(shown,frame,true),contactScopeKey(shown,{...frame,at:"2026-12-11T12:00:01Z"},true));
});
test("only matching backend-approved contacts can become render geometry",()=>{
  assert.equal(selectContactLines(snapshot,[station],frame).length,1);
  assert.deepEqual(selectContactLines(snapshot,[],frame),[]);
  assert.deepEqual(selectContactLines(snapshot,[{...station,enabled:false}],frame),[]);
  assert.deepEqual(selectContactLines(snapshot,[{...station,max_range_km:300}],frame),[]);
  assert.deepEqual(selectContactLines(snapshot,[station],{...frame,objects:[{id:2,runId:"b"}]}),[]);
  assert.deepEqual(selectContactLines(snapshot,[station],{...frame,at:"2026-12-11T12:00:01Z"}),[]);
  assert.deepEqual(selectContactLines({...snapshot,contacts:[{...snapshot.contacts[0],visible:false}]},[station],frame),[]);
});
test("orbit contact line uses true altitude rather than cone extent",()=>{
  const line=selectContactLines(snapshot,[station],frame)[0];
  const geometry=buildContactGeometry([line],8192);
  assert.equal(geometry.globe.length,8);
  assert.equal(geometry.globe[2],0);
  assert.equal(geometry.globe[6],500000);
  const distant=buildContactGeometry([{...line,target:[6371+35786,0,0]}],8192);
  assert.equal(distant.globe[6],35786000);
  assert.equal(buildContactGeometry([],8192).globe.length,0);
});
test("flat contact geometry clips antimeridian and poles without nonfinite values",()=>{
  const line=selectContactLines(snapshot,[station],frame)[0];
  for(const s of [{...line,station:{lat:0,lon:179},target:[-6870,-100,0]},{...line,station:{lat:90,lon:0},target:[0,0,6871]}]){
    const geometry=buildContactGeometry([s],8192);
    assert.ok([...geometry.globe,...geometry.flat].every(Number.isFinite));
    for(let i=0;i<geometry.flat.length;i+=8){
      for(const j of [i,i+1,i+4,i+5])assert.ok(geometry.flat[j]>=-.001&&geometry.flat[j]<=8192.001);
      assert.ok(Math.abs(geometry.flat[i]-geometry.flat[i+4])<=4096.001);
    }
  }
});


import {productScopeKey,productRequestFromScope,selectProductLines,productNeedsRefresh,ecefTarget} from "../app/domain/contact.ts";
test("cached scope changes only with physical station geometry or propagation generation",()=>{
  const readyFrame={at,objects:[{id:2,runId:"a",target:[6871,0,0]}]};
  const key=productScopeKey([station],readyFrame,true);
  assert.deepEqual(productRequestFromScope(key),{station_ids:[1],runs:[{satellite_id:2,run_id:"a"}]});
  assert.equal(productScopeKey([{...station,name:"renamed",updated_at:"later"}],{at:"2026-12-11T12:00:01Z",objects:[{id:2,runId:"a",target:[6871,50,0]}]},true),key);
  assert.notEqual(productScopeKey([{...station,min_elevation_deg:20}],readyFrame,true),key);
  assert.notEqual(productScopeKey([station],{...readyFrame,objects:[{id:2,runId:"b",target:[6871,0,0]}]},true),key);
  assert.equal(productScopeKey([station],readyFrame,false),"");
  assert.equal(productScopeKey([{...station,enabled:false}],readyFrame,true),"");
  assert.deepEqual(ecefTarget({x_ecef_km:1,y_ecef_km:2,z_ecef_km:3}),[1,2,3]);
  assert.equal(ecefTarget({x_ecef_km:1,y_ecef_km:NaN,z_ecef_km:3}),null);
});
test("cached products drive half-open time membership and moving orbital endpoints",()=>{
  const readyFrame={at,objects:[{id:2,runId:"a",target:[6871,0,0]}]};
  const interval={start:at,end:"2026-12-11T12:05:00Z"};
  const cached={stations:[{...station,geometry_key:"g"}],
    runs:[{satellite_id:2,run_id:"a",is_mock:false,freshness:"fresh",valid_until:"2026-12-12T12:00:00Z"}],
    products:[{station_id:1,satellite_id:2,run_id:"a",geometry_key:"g",status:"ready",coverage:[interval],windows:[interval]}]};
  const wall=Date.parse(at);
  assert.equal(productNeedsRefresh(cached),false);
  assert.equal(selectProductLines(cached,[station],readyFrame,wall).length,1);
  const moved={at:"2026-12-11T12:00:01Z",objects:[{id:2,runId:"a",target:[6871,20,0]}]};
  assert.deepEqual(selectProductLines(cached,[station],moved,wall)[0].target,[6871,20,0]);
  assert.equal(selectProductLines(cached,[station],{...moved,at:interval.end},wall).length,0);
  assert.equal(selectProductLines(cached,[station],moved,Date.parse("2026-12-12T12:00:00Z")).length,0);
  assert.equal(selectProductLines(cached,[{...station,max_range_km:100}],moved,wall).length,0);
  assert.equal(selectProductLines(cached,[],moved,wall).length,0);
  assert.equal(selectProductLines(cached,[station],{...moved,objects:[{...moved.objects[0],runId:"b"}]},wall).length,0);
  const pending={...cached,products:[{...cached.products[0],status:"pending"}]};
  assert.equal(productNeedsRefresh(pending),true);
  assert.equal(selectProductLines(pending,[station],moved,wall).length,0);
  assert.equal(selectProductLines({...cached,products:[{...cached.products[0],coverage:[]}]},[station],moved,wall).length,0);
});


import {admittedContactFrame,batchProductRequests} from "../app/domain/contact.ts";
test("global admission keeps orbital display scope independent and batches every admitted object",()=>{
  const largeFrame={at,objects:Array.from({length:5000},(_,i)=>({id:i+1,runId:"r"+(i+1),target:[6871,0,0]}))};
  const admittedIds=Array.from({length:1000},(_,i)=>i*2+1);
  const admitted=admittedContactFrame(largeFrame,{max_monitored_satellites:1000,satellite_ids:admittedIds});
  assert.equal(largeFrame.objects.length,5000);
  assert.deepEqual(admitted.objects.map(o=>o.id),admittedIds);
  const request=productRequestFromScope(productScopeKey(Array.from({length:8},(_,i)=>({...station,id:i+1})),admitted,true));
  const batches=batchProductRequests(request,512,1024);
  assert.ok(batches.every(b=>b.runs.length<=512&&b.runs.length*b.station_ids.length<=1024));
  assert.deepEqual(batches.flatMap(b=>b.runs.map(r=>r.satellite_id)),admittedIds);
  assert.equal(admittedContactFrame(largeFrame,null),null);
});


import {contactPlacement} from "../app/domain/contact-geometry.ts";
test("contact placement follows the active single/group mode independently",()=>{
  assert.equal(contactPlacement("satellite","ground","orbit"),"nadir");
  assert.equal(contactPlacement("satellite","orbit","nadir"),"orbit");
  assert.equal(contactPlacement("group","ground","orbit"),"orbit");
  assert.equal(contactPlacement("group","orbit","nadir"),"nadir");
});
test("nadir contact is a zero-altitude great-circle arc ending at the actual subpoint",()=>{
  const line=selectContactLines(snapshot,[station],frame)[0];
  const r=42157,lon=70*Math.PI/180,lat=20*Math.PI/180;
  const target=[r*Math.cos(lat)*Math.cos(lon),r*Math.cos(lat)*Math.sin(lon),r*Math.sin(lat)];
  const nadir=buildContactGeometry([{...line,target}],8192,"nadir");
  assert.equal(nadir.placement,"nadir");
  assert.ok(nadir.globe.length>8);
  assert.ok([...nadir.globe,...nadir.flat].every(Number.isFinite));
  for(const vertices of [nadir.globe,nadir.flat]){
    for(let i=2;i<vertices.length;i+=4)assert.equal(vertices[i],0);
  }
  assert.ok(Math.abs(nadir.globe.at(-4)/8192-(70/360+.5))<1e-6);
  assert.ok(Math.abs(nadir.globe.at(-3)/8192-(1-Math.asinh(Math.tan(lat))/Math.PI)/2)<1e-6);
  const orbit=buildContactGeometry([{...line,target}],8192,"orbit");
  assert.equal(orbit.globe.length,8);
  assert.ok(orbit.globe[6]>35000000);
  const seam=buildContactGeometry([{...line,station:{lat:0,lon:179},target:[-r,-1000,0]}],8192,"nadir");
  for(let i=0;i<seam.flat.length;i+=8){
    for(const j of [i,i+1,i+4,i+5])assert.ok(seam.flat[j]>=-.001&&seam.flat[j]<=8192.001);
    assert.ok(Math.abs(seam.flat[i]-seam.flat[i+4])<=4096.001);
  }
});
