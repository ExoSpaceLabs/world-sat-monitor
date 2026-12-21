import test from "node:test";
import assert from "node:assert/strict";
import {timelineRows} from "../app/domain/contact-timeline.ts";
const iso=n=>new Date(n*1000).toISOString();
const station={id:1,name:"GS",enabled:true,latitude_deg:1,longitude_deg:2,altitude_m:0,min_elevation_deg:5,max_range_km:null};
const run={satellite_id:9,run_id:"r",is_mock:false,freshness:"fresh",valid_until:iso(100),generated_at:iso(0),start_time:iso(0),end_time:iso(120)};
const product={station_id:1,satellite_id:9,run_id:"r",geometry_key:"g",status:"ready",coverage:[{start:iso(10),end:iso(60)}],windows:[{start:iso(5),end:iso(20)},{start:iso(50),end:iso(70)}]};
const data={stations:[{...station,geometry_key:"g"}],runs:[run],products:[product]};
const rows=(d=data,s=station,start=0,end=80000,wall=1000)=>timelineRows([s],d,9,"r",start,end,wall)[0];
test("coverage and windows are clipped to run, window and coverage",()=>{
  assert.deepEqual(rows(data,station,15000,55000).segments,[{start:15000,end:55000,kind:"covered"},{start:15000,end:20000,kind:"visible"},{start:50000,end:55000,kind:"visible"}]);
});
test("known zero visibility is distinct from missing coverage",()=>{
  const ready=rows({...data,products:[{...product,windows:[]}]});
  assert.equal(ready.status,"ready");
  assert.deepEqual(ready.segments,[{start:10000,end:60000,kind:"covered"}]);
  assert.deepEqual(rows(data,station,70000,90000).segments,[]);
  assert.equal(rows(null).status,"unavailable");
});
test("expired and stale predictions never display as visible",()=>{
  const stale=rows(data,station,0,80000,101000);
  assert.equal(stale.status,"stale");
  assert.deepEqual(stale.segments,[{start:10000,end:60000,kind:"stale"}]);
  const partial=rows({...data,runs:[{...run,valid_until:iso(55)}]});
  assert.deepEqual(partial.segments.slice(-2),[{start:50000,end:55000,kind:"visible"},{start:55000,end:60000,kind:"stale"}]);
});
test("synthetic run is labeled, pending or invalid geometry stays unknown",()=>{
  assert.equal(rows({...data,runs:[{...run,is_mock:true,valid_until:null}]},station,0,80000,150000).synthetic,true);
  assert.equal(rows({...data,products:[{...product,status:"pending"}]}).status,"pending");
  assert.equal(rows(data,{...station,min_elevation_deg:6}).status,"unavailable");
  assert.deepEqual(rows({...data,products:[{...product,geometry_key:"bad"}]}).segments,[]);
});
