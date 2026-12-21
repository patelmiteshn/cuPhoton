import {marked} from 'marked';
import DOMPurify from 'dompurify';
const tags=['p','br','strong','em','del','s','h1','h2','h3','h4','h5','h6','ul','ol','li','blockquote','pre','code','hr','table','thead','tbody','tr','th','td','a','img'];
window.renderHermesMarkdown=(element,source)=>{
 const fragment=DOMPurify.sanitize(marked.parse(String(source||''),{gfm:true,breaks:true,async:false}),{ALLOWED_TAGS:tags,ALLOWED_ATTR:['href','src','alt','title','class','start','align'],RETURN_DOM_FRAGMENT:true});
 for(const a of fragment.querySelectorAll('a')){
  try{const url=new URL(a.getAttribute('href'),location.href);if(!['http:','https:','mailto:'].includes(url.protocol))a.removeAttribute('href');else{a.target='_blank';a.rel='noopener noreferrer';}}catch{a.removeAttribute('href');}
 }
 for(const img of fragment.querySelectorAll('img')){
  try{const url=new URL(img.getAttribute('src'),location.href);if(url.origin!==location.origin||!/^\/(runs|tool-artifacts|rubin-assets)\//.test(url.pathname))throw Error('Unsupported image source');img.loading='lazy';img.alt=img.alt||'Hermes result image';}catch{img.replaceWith(document.createTextNode(img.alt||''));}
 }
 for(const table of fragment.querySelectorAll('table')){const wrap=document.createElement('div');wrap.className='markdown-table';table.replaceWith(wrap);wrap.append(table);}
 element.replaceChildren(fragment);element.classList.add('markdown-output');
};
