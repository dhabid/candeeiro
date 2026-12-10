
(function(){
var CFG=window.CFG||{};
function $(id){return document.getElementById(id);}
function esc(s){return (s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function each(sel,fn){Array.prototype.forEach.call(document.querySelectorAll(sel),fn);}

each('.you-name',function(e){e.textContent=CFG.you||'';});
if($('hdrMe'))$('hdrMe').textContent=CFG.me||'';
if($('hdrYou'))$('hdrYou').textContent=CFG.you||'';
document.title=(CFG.me||'')+' \u2192 '+(CFG.you||'');

/* populate settings from CFG */
var S=CFG.settings||{};
function byName(n){return document.querySelector('[name='+n+']');}
function chk(n,v){var e=byName(n);if(e)e.checked=!!v;}
function val(n,v){var e=byName(n);if(e&&v!=null)e.value=v;}
chk('light_enabled',S.light_enabled);chk('light_offnight',S.light_offnight);chk('sleep_enabled',S.sleep_enabled);
val('light_start',S.light_start);val('light_end',S.light_end);
val('sleep_start',S.sleep_start);val('sleep_end',S.sleep_end);
val('light_color',S.light_color);val('pulse_color',S.pulse_color);

/* app accent colour (tints the whole UI, live) */
var APPLE=['#FF2D55','#FF3B30','#FF9500','#FFCC00','#34C759','#30B0C7','#0A84FF','#5856D6','#AF52DE'];
function shade(hex,f){var n=parseInt(hex.slice(1),16),r=(n>>16)&255,g=(n>>8)&255,b=n&255;
  function s(x){x=Math.round(x*f);return x<0?0:(x>255?255:x);}
  return '#'+((1<<24)+(s(r)<<16)+(s(g)<<8)+s(b)).toString(16).slice(1);}
function markSwatch(hex){each('#swatches button',function(b){
  b.classList.toggle('sel',b.getAttribute('data-c').toLowerCase()===hex.toLowerCase());});}
function applyAccent(hex){var st=document.documentElement.style;
  st.setProperty('--me1',hex);st.setProperty('--me2',shade(hex,0.88));st.setProperty('--me-accent',hex);
  CFG.meA=hex;markSwatch(hex);
  if($('tab-climate').classList.contains('active'))loadHistory(curRange);}
(function(){
  var acc=S.accent||CFG.meA||'#FF2D55', sw=$('swatches');
  if(sw){APPLE.forEach(function(c){var b=document.createElement('button');b.type='button';
    b.setAttribute('data-c',c);b.style.background=c;b.setAttribute('aria-label','Accent '+c);
    b.addEventListener('click',function(){$('accentInput').value=c;applyAccent(c);saveSettings();});
    sw.appendChild(b);});}
  var inp=$('accentInput');
  if(inp){inp.value=acc;
    // 'input' = live drag (browsers that support it); 'change' = when the
    // native colour picker is dismissed. Bind both so the tint never waits.
    inp.addEventListener('input',function(){applyAccent(inp.value);});
    inp.addEventListener('change',function(){applyAccent(inp.value);});}
  applyAccent(acc);
})();

var tzs=$('tz');
if(tzs){var oa=document.createElement('option');oa.value='auto';oa.textContent='Automático (Portugal)';if(CFG.tz_auto)oa.selected=true;tzs.appendChild(oa);
  for(var o=-12;o<=14;o++){var op=document.createElement('option');op.value=o;
  op.textContent='UTC'+(o>=0?'+':'')+o;if(!CFG.tz_auto&&o===CFG.tz)op.selected=true;tzs.appendChild(op);}}

/* tabs */
function showTab(name){
  each('.tab',function(t){t.classList.toggle('active',t.id==='tab-'+name);});
  each('.tabbtn',function(b){b.classList.toggle('active',b.getAttribute('data-tab')===name);});
  document.body.classList.toggle('chat-active',name==='chat');
  if(name==='chat')loadMessages();
  if(name==='climate')loadHistory(curRange);
  window.scrollTo(0,0);
}
each('.tabbtn',function(b){b.addEventListener('click',function(){showTab(b.getAttribute('data-tab'));});});

/* send */
function sendLocal(t){fetch('/send',{method:'POST',body:new URLSearchParams({msg:t})}).then(function(){
  setTimeout(refresh,250);setTimeout(loadMessages,350);}).catch(function(){});}
$('sendbtn').addEventListener('click',function(){
  var b=$('sendbtn');b.classList.add('sent');setTimeout(function(){b.classList.remove('sent');},500);
  var t=$('msg').value.trim();$('msg').value='';sendLocal(t);
});
function chatSend(){var t=$('chatInput').value.trim();if(!t)return;$('chatInput').value='';sendLocal(t);}
$('chatSend').addEventListener('click',chatSend);
$('chatInput').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();chatSend();}});

/* battery gauge */
function setBattery(pct,chg){
  var f=$('battFill');if(!f)return;
  var p=(pct==null)?0:Math.max(0,Math.min(100,pct));
  f.setAttribute('width',(p/100*20).toFixed(1));
  f.setAttribute('fill',pct==null?'#8a8a8e':(p<=20?'#FF3B30':(p<=50?'#FFCC00':'#34C759')));
  var bolt=$('battBolt');if(bolt)bolt.style.display=chg?'block':'none';
}

/* live state */
function arrow(v){return v>0?'\u2191':(v<0?'\u2193':'\u2192');}
var _rBusy=false;
function refresh(){
  if(_rBusy)return;_rBusy=true;   /* never stack polls on a slow lamp */
  var done=function(){_rBusy=false;};
  fetch('/state',{cache:'no-store'}).then(function(r){done();return r.json();},function(e){done();throw e;}).then(function(s){
    var b=s.batt||{};
    $('battpct').textContent=(b.pct==null?'--':b.pct)+'%';
    setBattery(b.pct,b.chg);
    var last=s.last||{};
    $('homeLast').textContent=last.txt?last.txt:(last.t?'\u2665':'Ainda sem mensagens');
    var p=s.partner||{},he=$('homeEnv');
    if(p.t!=null){he.style.display='inline-flex';
      he.innerHTML='\uD83C\uDF21\uFE0F '+Math.round(p.t)+'\u00b0 \u00b7 \uD83D\uDCA7 '+Math.round(p.h)+'%';}
    else he.style.display='none';
    var L=s.local||{};
    $('cTemp').textContent=(L.t==null?'--':Math.round(L.t));
    $('cHum').textContent=(L.h==null?'--':Math.round(L.h));
    $('cTmin').textContent=(L.tmin==null?'--':Math.round(L.tmin));
    $('cTmax').textContent=(L.tmax==null?'--':Math.round(L.tmax));
    $('cTrend').textContent=arrow(L.tt||0);
    $('pTemp').textContent=(p.t==null?'--':Math.round(p.t));
    $('pHum').textContent=(p.h==null?'--':Math.round(p.h));
    if(s.log)$('log').innerHTML=s.log.map(esc).join('<br>');
  }).catch(function(){});
}

/* messages */
function fmt(t){var d=new Date(t*1000),h=d.getHours(),m=d.getMinutes();
  return (h<10?'0':'')+h+':'+(m<10?'0':'')+m;}
function loadMessages(){
  fetch('/api/messages',{cache:'no-store'}).then(function(r){return r.json();}).then(function(d){
    var st=d.stats||{};
    $('stBeats').textContent=st.beats||0;$('stStreak').textContent=st.streak||0;$('stLongest').textContent=st.longest||0;
    var c=$('chat'),msgs=d.msgs||[];
    if(!msgs.length){c.innerHTML='<div class="empty">Ainda sem mensagens.<br>Envia um coração \u2665</div>';return;}
    var html='';
    for(var i=0;i<msgs.length;i++){var m=msgs[i];
      html+='<div class="bubble '+(m.who==='me'?'me':'them')+'">'+(m.txt?esc(m.txt):'\u2665')+
            '<span class="bt">'+fmt(m.t)+'</span></div>';}
    c.innerHTML=html;c.scrollTop=c.scrollHeight;
  }).catch(function(){});
}

/* history chart */
var curRange='week';
each('#rangeSeg button',function(b){b.addEventListener('click',function(){
  curRange=b.getAttribute('data-range');
  each('#rangeSeg button',function(x){x.classList.toggle('active',x===b);});
  loadHistory(curRange);
});});
function loadHistory(rng){
  fetch('/api/history?range='+rng,{cache:'no-store'}).then(function(r){return r.json();})
    .then(drawChart).catch(function(){});
}
function drawChart(d){
  var el=$('chart');if(!el)return;
  var t=d.t||[],tp=d.temp||[],hp=d.hum||[];
  if(t.length<2){el.innerHTML='<div class="empty">Dados insuficientes.<br>Regista uma leitura a cada 30 min.</div>';return;}
  var W=320,H=170,PL=6,PR=6,PT=14,PB=22,iw=W-PL-PR,ih=H-PT-PB;
  var t0=t[0],t1=t[t.length-1],tr=(t1-t0)||1;
  function rng(a){var mn=Math.min.apply(null,a),mx=Math.max.apply(null,a);
    if(mn===mx){mn-=1;mx+=1;}var pad=(mx-mn)*0.15;return [mn-pad,mx+pad];}
  var tR=rng(tp),hR=rng(hp);
  function X(v){return PL+(v-t0)/tr*iw;}
  function Yt(v){return PT+ih-(v-tR[0])/(tR[1]-tR[0])*ih;}
  function Yh(v){return PT+ih-(v-hR[0])/(hR[1]-hR[0])*ih;}
  var tpts=[],hpts=[];
  for(var i=0;i<t.length;i++){tpts.push(X(t[i]).toFixed(1)+','+Yt(tp[i]).toFixed(1));
    hpts.push(X(t[i]).toFixed(1)+','+Yh(hp[i]).toFixed(1));}
  var area='M'+PL+','+(PT+ih);
  for(var a=0;a<tpts.length;a++)area+=' L'+tpts[a];
  area+=' L'+X(t1).toFixed(1)+','+(PT+ih)+' Z';
  var grid='';
  for(var g=0;g<=2;g++){var gy=(PT+g/2*ih).toFixed(1);
    grid+='<line class="grid" x1="'+PL+'" y1="'+gy+'" x2="'+(W-PR)+'" y2="'+gy+'"/>';}
  var lbl='',n=3;
  for(var k=0;k<n;k++){var tt=t0+(t1-t0)*k/(n-1),dt=new Date(tt*1000);
    lbl+='<text class="xl" x="'+X(tt).toFixed(1)+'" y="'+(H-6)+'" text-anchor="'+
      (k===0?'start':(k===n-1?'end':'middle'))+'">'+(dt.getMonth()+1)+'/'+dt.getDate()+'</text>';}
  var tc=CFG.meA||'#FF375F',hc='#32ADE6';
  el.innerHTML='<svg viewBox="0 0 '+W+' '+H+'"><defs><linearGradient id="gt" x1="0" y1="0" x2="0" y2="1">'+
    '<stop offset="0" stop-color="'+tc+'" stop-opacity="0.35"/><stop offset="1" stop-color="'+tc+'" stop-opacity="0"/>'+
    '</linearGradient></defs>'+grid+'<path d="'+area+'" fill="url(#gt)"/>'+
    '<polyline points="'+hpts.join(' ')+'" fill="none" stroke="'+hc+'" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" opacity="0.85"/>'+
    '<polyline points="'+tpts.join(' ')+'" fill="none" stroke="'+tc+'" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>'+lbl+'</svg>';
}

/* settings autosave */
var _st;
/* one settings request at a time: while one is on its way, later changes
   wait and only the newest is sent, so a colour drag can't flood the lamp */
var _sBusy=false,_sAgain=false;
function postSettings(){var f=$('setform');if(!f)return;
  if(_sBusy){_sAgain=true;return;}_sBusy=true;_sAgain=false;
  fetch('/settings',{method:'POST',body:new URLSearchParams(new FormData(f))})
    .catch(function(){}).then(function(){_sBusy=false;if(_sAgain)postSettings();});}
function saveSettings(){clearTimeout(_st);_st=setTimeout(postSettings,400);}
(function(){var els=document.querySelectorAll('#setform input,#setform select');
  for(var i=0;i<els.length;i++){els[i].addEventListener('input',saveSettings);els[i].addEventListener('change',saveSettings);}})();

/* sheet */
$('gear').addEventListener('click',function(){$('sheet').classList.add('open');});
$('sheetClose').addEventListener('click',function(){$('sheet').classList.remove('open');});
$('sheetBack').addEventListener('click',function(){$('sheet').classList.remove('open');});

refresh();setInterval(refresh,5000);
setInterval(function(){if($('tab-chat').classList.contains('active'))loadMessages();},6000);
loadHistory(curRange);
})();
