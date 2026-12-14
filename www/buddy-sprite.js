/* Kefi Buddy – shared by the desktop buddy window and the browser pop-out.
   KefiBuddy.apply(el, {raw, rm}) : default pixel robot, or a custom image (raw = data URL),
   rm = remove a plain background (flood-fill from the corners). */
(function(){
var G=[
".......ww.......",
".......oo.......",
"..oooooooooooo..",
".obbbbbbbbbbbbo.",
".oblllbbbbbbbbo.",
".obvvvvvvvvvvbo.",
".obveevvvveevbo.",
".obveevvvveevbo.",
".obvvvvvvvvvvbo.",
".obbbbbbbbbbbbo.",
"..oooooooooooo..",
"....oooooooo....",
"...obbbbbbbbo...",
"..obbbbwwbbbbo..",
"...obbbbbbbbo...",
"....obb..bbo....",
"....ooo..ooo...."];
var C={o:'#0b1b4d',b:'#2f7bff',l:'#8cc2ff',v:'#0e1a3a',e:'#5ff3ff',w:'#ffffff'};
function svg(blink){
  var r='';
  G.forEach(function(row,y){for(var x=0;x<row.length;x++){
    var c=row[x]; if(c==='.')continue; if(blink&&y===6&&c==='e')c='v';
    r+='<rect x="'+x+'" y="'+y+'" width="1.02" height="1.02" fill="'+C[c]+'"/>';
  }});
  return '<svg viewBox="0 0 16 17" width="100%" height="100%" shape-rendering="crispEdges">'+r+'</svg>';
}
function proc(raw,rm,cb){
  var im=new Image();
  im.onload=function(){
    if(!rm){cb(raw);return}
    var w=im.naturalWidth,h=im.naturalHeight,c=document.createElement('canvas');c.width=w;c.height=h;
    var x=c.getContext('2d');x.drawImage(im,0,0);
    var d;try{d=x.getImageData(0,0,w,h)}catch(e){cb(raw);return}
    var p=d.data,seen=new Uint8Array(w*h),st=[];
    [[0,0],[w-1,0],[0,h-1],[w-1,h-1]].forEach(function(s){
      var i=(s[1]*w+s[0])*4,r=p[i],g=p[i+1],b=p[i+2],a=p[i+3];
      st.push(s[1]*w+s[0]);
      while(st.length){
        var k=st.pop();if(seen[k])continue;
        var o=k*4;
        if(Math.abs(p[o]-r)+Math.abs(p[o+1]-g)+Math.abs(p[o+2]-b)+Math.abs(p[o+3]-a)>60)continue;
        seen[k]=1;p[o+3]=0;
        var px=k%w,py=(k-px)/w;
        if(px>0)st.push(k-1);if(px<w-1)st.push(k+1);if(py>0)st.push(k-w);if(py<h-1)st.push(k+w);
      }
    });
    x.putImageData(d,0,0);cb(c.toDataURL('image/png'));
  };
  im.onerror=function(){cb(raw)};
  im.src=raw;
}
window.KefiBuddy={
  apply:function(el,s){
    s=s||{};
    var st=el._kb||(el._kb={});
    if(!st.init){
      st.init=true;
      var d=el.ownerDocument,sty=d.createElement('style');
      sty.textContent='@keyframes kbob{50%{transform:translateY(-6px)}}';var rn=el.getRootNode&&el.getRootNode();(rn&&rn.host?rn:d.head).appendChild(sty);
      el.style.animation='kbob 2.4s ease-in-out infinite';
      st.t=setInterval(function(){
        if(!el.isConnected){clearInterval(st.t);return}
        if(st.custom)return;
        el.innerHTML=svg(true);setTimeout(function(){if(!st.custom)el.innerHTML=svg(false)},140);
      },3600);
    }
    if(!s.raw){st.custom=false;st.key=null;el.innerHTML=svg(false);return}
    st.custom=true;
    var key=s.raw.length+':'+(s.rm?1:0)+':'+s.raw.slice(-48);
    if(st.key===key)return;
    st.key=key;
    proc(s.raw,!!s.rm,function(url){
      if(st.key!==key)return;
      el.innerHTML='<img src="'+url+'" draggable="false" style="width:100%;height:100%;object-fit:contain;display:block;pointer-events:none;-webkit-user-drag:none">';
    });
  }
};
})();
