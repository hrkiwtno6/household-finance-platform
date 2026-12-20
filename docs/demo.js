// Synthetic fixtures only. No network requests or financial account access.
const el = id => document.getElementById(id);
const yen = n => (n < 0 ? '−' : '') + '¥' + Math.abs(n).toLocaleString('ja-JP');
const labels = ['食費', '日用品', '交通', '趣味'];
const colors = ['#27816c', '#74b8a3', '#da9c53', '#9286cb'];
const fixtures = [2,3,4].map((m,i) => [
  [18,'緑のマルシェ',0,4680 + 110*i,true],
  [16,'月の書店',3,1820 + 320*i,false],
  [14,'南北バス',2,2300 + 900*i,false],
  [12,'木の実ストア',1,6900 - 600*i,true],
  [9,'森のスーパー',0,12540 + 680*i,true],
  [8,'ひかり映画館',3,3200,true],
  [6,'小麦ベーカリー・返金',0,-200,true],
  [4,'空色カフェ',0,800,false],
  [2,'小麦ベーカリー',0,1200,true]
]);
let data = structuredClone(fixtures), month = 2, filter = 0;
function render() {
  const rows = data[month];
  const sum = list => list.reduce((a,r) => a+r[3],0);
  const total = sum(rows), share = sum(rows.filter(r=>r[4]));
  el('month').textContent = '2025年'+(month+2)+'月';
  el('prev').disabled = month===0;
  el('next').disabled = month===2;
  el('count').textContent = rows.length+'件';
  el('total').textContent = yen(total);
  el('shared').textContent = '共用 '+yen(share);
  el('personal').textContent = '個人 '+yen(total-share);
  el('portion').style.width = Math.max(0,Math.min(100,100*share/total))+'%';
  el('cats').innerHTML = labels.map((name,i)=>{
    const cost = sum(rows.filter(r=>r[2]===i));
    return `<div class="cat">${name}<i style="width:${cost/total*100}%;background:${colors[i]}"></i><b>${yen(cost)}</b></div>`;
  }).join('');
  el('tabs').innerHTML = ['すべて','共用','個人'].map((name,i)=>`<button aria-pressed="${filter===i}" data-index="${i}">${name}</button>`).join('');
  el('rows').innerHTML = rows.map(([day,name,category,cost,shared],i)=>{
    if (filter && shared !== (filter===1)) return '';
    const scope = shared?'共用':'個人';
    return `<div class="item"><span>${month+2}/${day}</span><b>${name}</b><span>${labels[category]}</span><button class="${shared?'':'mine'}" data-index="${i}" aria-label="${name}の区分を変更、現在は${scope}">${scope}</button><b class="amount">${yen(cost)}</b></div>`;
  }).join('') || '<p>この区分の明細はありません。</p>';
  el('pairs').innerHTML = [
    ['2日　小麦ベーカリー　¥1,200','同日の通知と一致'],
    ['4日　空色カフェ　¥800','3日の通知と照合（1日差）'],
    ['6日　小麦ベーカリー　−¥200','明細のみ・返金'],
    ['7日　利用通知　¥500','未突合・集計から除外']
  ].map(([a,b])=>`<div class="line pair">${a}<b>${b}</b></div>`).join('');
}
el('tabs').onclick = e => { if(e.target.tagName==='BUTTON'){filter=Number(e.target.dataset.index);render()} };
el('rows').onclick = e => {
  if (e.target.tagName!=='BUTTON') return;
  const row = data[month][Number(e.target.dataset.index)];
  row[4]=!row[4]; render();
};
el('prev').onclick=()=>{month--;render()};
el('next').onclick=()=>{month++;render()};
el('reset').onclick=()=>{data=structuredClone(fixtures);filter=0;month=2;render()};
render();
