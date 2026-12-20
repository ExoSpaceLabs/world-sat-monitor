import {test} from "node:test";
import assert from "node:assert/strict";
import {readBulkProgress} from "../app/services/ground-station-catalogue-api.ts";

const encoder=new TextEncoder();
const progress=(processed,imported=processed)=>({type:"progress",total:2,processed,imported,skipped:processed-imported,failed:0});
const result={total:2,imported:1,skipped:1,failed:0,outcomes:[
  {provider:"satnogs",provider_station_id:"é",status:"imported",reason:null},
  {provider:"esa_estrack",provider_station_id:"é",status:"skipped",reason:"already_imported"},
]};
const line=value=>JSON.stringify(value)+"\n";
const response=body=>new Response(body,{headers:{"Content-Type":"application/x-ndjson"}});

test("bulk progress arrives before the result and survives arbitrary byte boundaries",async()=>{
  let controller,notify;
  const observed=[];
  const first=new Promise(resolve=>{notify=resolve;});
  const body=new ReadableStream({start(c){controller=c;}});
  const pending=readBulkProgress(response(body),p=>{observed.push(p.processed);if(p.processed===1)notify();});
  const initial=encoder.encode(line(progress(0))+line(progress(1)));
  controller.enqueue(initial.slice(0,7));
  controller.enqueue(initial.slice(7));
  await first;
  assert.deepEqual(observed,[0,1]);
  const final=encoder.encode(line(progress(2,1))+line({type:"result",result}));
  for(const byte of final)controller.enqueue(Uint8Array.of(byte));
  controller.close();
  assert.deepEqual(await pending,result);
  assert.deepEqual(observed,[0,1,2]);
});

test("incomplete or failed stream never reports a successful import",async()=>{
  await assert.rejects(readBulkProgress(response(line(progress(0))+line(progress(1))),()=>{}),/interrupted/);
  await assert.rejects(readBulkProgress(response(line(progress(0))+line({type:"error",detail:"Committed batches retained"})),()=>{}),/Committed batches retained/);
  await assert.rejects(readBulkProgress(response(line(progress(2,1))+line(progress(1))),()=>{}),/Invalid catalogue progress/);
  await assert.rejects(readBulkProgress(response(line(progress(1))+line({type:"result",result})),()=>{}),/Incomplete catalogue import result/);
  await assert.rejects(readBulkProgress(new Response(JSON.stringify({detail:"catalogue changed"}),{status:409}),()=>{}),/catalogue changed/);
});
