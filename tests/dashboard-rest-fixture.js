window.Telegram={WebApp:{ready(){},expand(){},initData:'fixture'}};
window.posts=0;
window.rest={week_limit:2,week_used:0,weekdays:[],week_days:[],is_rest_day:false,can_rest_today:true};
window.fetch=async (url,options)=>{
 const u=new URL(url);
 if (u.pathname==='/api/rest'){
  if (options.method!=='POST'||JSON.stringify(JSON.parse(options.body))!=='{"today":true}')throw Error('Incorrect mutation');
  window.posts++;
  if(!window.releaseRest)Object.assign(rest,{is_rest_day:true,can_rest_today:false,week_used:1});
  return Response.json(rest);
 }
 if(u.pathname!=='/api/dashboard')throw Error('Unexpected request');
 const totals={target:100,debt:0,period_done:5,period_target:100,period_fulfilled:5};
 const day='2026-12-07',end=u.searchParams.get('date')||day;
 return Response.json({history:[],user:{id:1,name:'Test'},member:{id:1,name:'Test'},timezone:'Europe/Warsaw',start:end,end,day,first_day:'2026-12-01',
 exercises:{pushup:totals,squat:totals},rest,period_rest_days:rest.is_rest_day?[day]:[]});
};
