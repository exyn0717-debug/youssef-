/* Small, dependency-free study experience helpers.
   The course content stays untouched; this file only handles motion and local study state. */
(function(){
'use strict';

const reducedMotion=()=>{
  try{return !!window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;}catch{return false;}
};
const locale=()=>document.documentElement.lang==='en'?'en':'ar';
const formatNumber=value=>{
  const number=Number(value)||0;
  try{return new Intl.NumberFormat(locale()).format(number);}catch{return String(number);}
};
const dayKey=(date=new Date())=>{
  const d=date instanceof Date?date:new Date(date);
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
};
const previousDay=(date=new Date())=>new Date(date.getFullYear(),date.getMonth(),date.getDate()-1);
const streakOf=state=>state&&state.streak&&typeof state.streak==='object'?state.streak:{count:0,last:''};
const validCount=value=>Number.isFinite(Number(value))?Math.max(0,Math.min(3650,Math.floor(Number(value)))):0;

/* A streak advances only on a real study action, never merely by opening the home page. */
function touch(state,date=new Date()){
  if(!state||typeof state!=='object')return state;
  const previous=streakOf(state),today=dayKey(date),yesterday=dayKey(previousDay(date));
  let count=validCount(previous.count);
  if(previous.last===today)count=Math.max(1,count);else count=previous.last===yesterday?count+1:1;
  state.streak={count,last:today};
  return state;
}
function currentStreak(state,date=new Date()){
  const previous=streakOf(state),today=dayKey(date),yesterday=dayKey(previousDay(date));
  return previous.last===today||previous.last===yesterday?validCount(previous.count):0;
}
function rememberRecent(state,id,max=15){
  if(!state||typeof id!=='string'||!id)return state;
  const recent=Array.isArray(state.recent)?state.recent.filter(x=>typeof x==='string'&&x!==id):[];
  state.recent=[id,...recent].slice(0,max);
  return state;
}
/* Keep one current review list. Correct answers clear old mistakes; wrong or unanswered ones are added. */
function updateMistakes(state,questions,answers){
  if(!state||!Array.isArray(questions)||!questions.length)return state;
  answers=Array.isArray(answers)?answers:[];
  const ids=questions.map(q=>q&&q.id).filter(Boolean);
  const wrong=questions.filter((q,n)=>q&&answers[n]!==q.correct).map(q=>q.id).filter(Boolean);
  const previous=Array.isArray(state.mistakes)?state.mistakes.filter(id=>typeof id==='string'):[];
  state.mistakes=[...new Set([...previous.filter(id=>!ids.includes(id)),...wrong])].slice(0,500);
  return state;
}

function animateValue(element,target,render,duration=260){
  if(!element)return;
  if(reducedMotion()||target===0){render(target);return;}
  const started=Date.now(),raf=typeof requestAnimationFrame==='function'?requestAnimationFrame:fn=>setTimeout(fn,16);
  const frame=()=>{
    if(reducedMotion()){render(target);return;}
    const progress=Math.min(1,(Date.now()-started)/duration);
    const eased=1-Math.pow(1-progress,3);
    render(target*eased);
    if(progress<1)raf(frame);else render(target);
  };
  raf(frame);
}

function reveal(element){
  if(!element||element.dataset.motionReady==='done')return;
  element.dataset.motionReady='done';
  element.classList.add('is-visible');
  setTimeout(()=>element.classList.remove('reveal-pending','is-visible'),320);
}

/* Cards are visible by default. JS only hides off-screen cards when it can observe them,
   so a failed observer, old browser, or reduced-motion preference never hides content. */
function initMotion(root=document,options={}){
  if(!root)return;
  const animate=options.animate!==false,revealCards=options.reveal!==false;
  const cards=revealCards?[...root.querySelectorAll('.subject-card,.stat,.lecture-row,.continue-card,.today-card,.quote-card,.lp-card,.chapter-card,.lp-file-row,.daily-card,.question-card')]:[];
  if(animate&&!reducedMotion()&&cards.length&&typeof IntersectionObserver==='function'){
    const observer=new IntersectionObserver(entries=>{
      entries.forEach(entry=>{if(entry.isIntersecting){observer.unobserve(entry.target);reveal(entry.target);}});
    },{threshold:.12,rootMargin:'0px 0px -24px'});
    cards.forEach(element=>{
      if(element.dataset.motionReady)return;
      const rect=element.getBoundingClientRect();
      if(rect.top<(window.innerHeight||800)&&rect.bottom>0)reveal(element);
      else{element.dataset.motionReady='pending';element.classList.add('reveal-pending');observer.observe(element);}
    });
  }
  const settle=()=>{
    root.querySelectorAll('[data-count]').forEach(element=>{
      const target=Number(element.dataset.count);
      if(Number.isFinite(target))element.textContent=formatNumber(Math.round(target));
    });
    root.querySelectorAll('[data-progress-ring]').forEach(element=>{
      const target=Math.max(0,Math.min(100,Number(element.dataset.progressRing)||0)),rounded=Math.round(target),label=element.querySelector('[data-ring-label]');
      element.style.setProperty('--value',String(rounded));if(label)label.textContent=`${formatNumber(rounded)}%`;
    });
  };
  if(!animate||reducedMotion()){settle();return;}
  root.querySelectorAll('[data-count]').forEach(element=>{
    const target=Number(element.dataset.count);
    if(!Number.isFinite(target))return;
    animateValue(element,target,value=>{element.textContent=formatNumber(Math.round(value));});
  });
  root.querySelectorAll('[data-progress-ring]').forEach(element=>{
    const target=Math.max(0,Math.min(100,Number(element.dataset.progressRing)||0));
    const label=element.querySelector('[data-ring-label]');
    animateValue(element,target,value=>{
      const rounded=Math.round(value);
      element.style.setProperty('--value',String(rounded));
      if(label)label.textContent=`${formatNumber(rounded)}%`;
    });
  });
}

function skeleton(){
  return `<div class="skeleton-page" aria-hidden="true"><div class="skeleton skeleton-title"></div><div class="skeleton skeleton-hero"></div><div class="stats-grid">${'<div class="card stat skeleton-stat"><div class="skeleton skeleton-icon"></div><div class="grow"><div class="skeleton skeleton-number"></div><div class="skeleton skeleton-line"></div></div></div>'.repeat(4)}</div><div class="subject-grid">${'<div class="card skeleton-card"><div class="skeleton skeleton-icon"></div><div class="skeleton skeleton-line"></div><div class="skeleton skeleton-line short"></div><div class="skeleton skeleton-ring"></div></div>'.repeat(6)}</div></div>`;
}

function confetti(){
  if(reducedMotion()||typeof document==='undefined'||!document.body)return;
  const layer=document.createElement('div');layer.className='confetti-layer';layer.setAttribute('aria-hidden','true');
  const colors=['#ef233c','#f59e0b','#22c55e','#6587bd','#ffffff'];
  for(let n=0;n<14;n++){
    const piece=document.createElement('span');piece.className='confetti-piece';
    piece.style.setProperty('--x',`${(Math.random()-.5)*70}vw`);
    piece.style.setProperty('--y',`${(Math.random()-.5)*55}vh`);
    piece.style.setProperty('--r',`${Math.round((Math.random()-.5)*540)}deg`);
    piece.style.setProperty('--color',colors[n%colors.length]);
    layer.append(piece);
  }
  document.body.append(layer);setTimeout(()=>layer.remove(),360);
}

window.EngExperience={initMotion,confetti,skeleton,touch,currentStreak,rememberRecent,updateMistakes,dayKey,formatNumber,reducedMotion};
})();
