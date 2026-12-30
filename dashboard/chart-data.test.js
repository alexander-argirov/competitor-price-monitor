"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const {groupDaily,windowDays,nearestIndex}=require("./chart-data.js");
const row=(date,price)=>({observed_date:date,price});
test("daily median is sorted and independent of observation order",()=>{
  const grouped=groupDaily([row("2026-03-01",4),row("2026-01-01",9),row("2026-01-01",3),row("2026-03-01",2),row("2026-03-01",1)]);
  assert.equal(grouped.length,2);
  assert.deepEqual(grouped[0],{time:Date.parse("2026-01-01"),median:6,min:3,max:9,count:2});
  assert.equal(grouped[1].median,2);
});
test("windows are anchored to the last observed date, never inventing points",()=>{
  const points=groupDaily([row("2026-01-01",1),row("2026-04-01",2),row("2026-04-30",3)]);
  assert.equal(windowDays(points,30).length,2);
  assert.deepEqual(windowDays(points,0),points);
  assert.equal(windowDays(points,1).length,1);
});
test("nearest point and empty selection",()=>{
  const points=groupDaily([row("2026-01-01",2),row("2026-01-10",3)]);
  assert.equal(nearestIndex(points,Date.parse("2026-01-07")),1);
  assert.equal(nearestIndex(points,0),0);
  assert.equal(nearestIndex([],0),-1);
});
test("invalid observations are ignored",()=>{
  assert.deepEqual(groupDaily([row("invalid",2),row("2026-01-01",NaN),row("2026-01-01",0)]),[]);
});
