"use strict";
// Chart functions are independent of the UI for regression tests.
(function(root){
  const DAY=86400000;
  function groupDaily(rows){
    const groups=new Map();
    for(const row of rows){
      const time=Date.parse(row.observed_date+"T00:00:00Z");
      const value=Number(row.price);
      if(!Number.isFinite(time)||!Number.isFinite(value)||value<=0)continue;
      if(!groups.has(time))groups.set(time,[]);
      groups.get(time).push(value);
    }
    return [...groups].sort((a,b)=>a[0]-b[0]).map(([time,values])=>{
      values.sort((a,b)=>a-b);
      const n=values.length,m=Math.floor(n/2);
      return {time,median:n%2?values[m]:(values[m-1]+values[m])/2,min:values[0],max:values[n-1],count:n};
    });
  }
  function windowDays(points,days){
    if(!points.length||!days)return points;
    const cutoff=points.at(-1).time-(days-1)*DAY;
    return points.filter(p=>p.time>=cutoff);
  }
  function nearestIndex(points,time){
    if(!points.length)return -1;
    let lo=0,hi=points.length-1;
    while(lo<hi){const mid=Math.floor((lo+hi)/2);if(points[mid].time<time)lo=mid+1;else hi=mid;}
    return lo>0 && time-points[lo-1].time<=points[lo].time-time?lo-1:lo;
  }
  const api={groupDaily,windowDays,nearestIndex};
  if(typeof module!=="undefined"&&module.exports)module.exports=api;
  else root.PriceChart=api;
})(globalThis);
