'use strict';

// This renderer creates text and allowlisted elements, never parses HTML.
function renderMarkdown(source, resolveUpload=()=>null) {
  const output=document.createDocumentFragment();
  const lines=source.replace(/\r\n?/g,'\n').split('\n');
  const listPattern=/^\s*([-*+]|\d+\.)\s+(.+)$/;
  const headingPattern=/^(#{1,6})\s+(.+)$/;
  const cells=line=>line.trim().replace(/^\||\|$/g,'').split('|').map(value=>value.trim());
  const tableAt=i=>lines[i]?.includes('|') && lines[i+1]?.includes('|') &&
    cells(lines[i+1]).length===cells(lines[i]).length && cells(lines[i+1]).every(value=>/^:?-{3,}:?$/.test(value));

  function inline(parent,text) {
    const tokens=/(!?)\[([^\]\n]*)\]\(([^\s)]+)\)|`([^`\n]+)`|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*/g;
    let start=0;
    for(const match of text.matchAll(tokens)){
      parent.append(text.slice(start,match.index));
      const [raw,image,label,url,code,strong,em]=match;
      const local=/^assets\/[a-zA-Z0-9_-]+\.(?:png|jpe?g|webp|gif)$/i.test(url||'');
      const imageSource=image&&(local?url:resolveUpload(url));
      if(imageSource){
        const img=document.createElement('img');img.src=imageSource;img.alt=label;parent.append(img);
      }else if(url && !image && (local || /^https?:\/\/[^\s\\]+$/i.test(url))){
        const a=document.createElement('a');a.href=url;a.textContent=label;
        a.target='_blank';a.rel='noopener noreferrer';parent.append(a);
      }else if(code||strong||em){
        const node=document.createElement(code?'code':strong?'strong':'em');
        node.textContent=code||strong||em;parent.append(node);
      }else parent.append(raw);
      start=match.index+raw.length;
    }
    parent.append(text.slice(start));
  }

  for(let i=0;i<lines.length;){
    const line=lines[i];
    if(!line.trim()){i++;continue;}
    const heading=line.match(headingPattern);
    const list=line.match(listPattern);
    if(heading){
      const title=document.createElement('h'+heading[1].length);
      inline(title,heading[2]);output.append(title);i++;
    }else if(tableAt(i)){
      const table=document.createElement('table');
      const head=table.createTHead().insertRow();
      const headers=cells(line);
      for(const text of headers){
        const th=document.createElement('th');th.scope='col';inline(th,text);head.append(th);
      }
      const body=table.createTBody();
      i+=2;
      while(lines[i]?.includes('|') && lines[i].trim()){
        const values=cells(lines[i++]),row=body.insertRow();
        headers.forEach((_,index)=>inline(row.insertCell(),values[index]||''));
      }
      const box=document.createElement('div');box.className='scroll';box.append(table);output.append(box);
    }else if(list){
      const ordered=/\d/.test(list[1]);
      const group=document.createElement(ordered?'ol':'ul');
      if(ordered)group.start=parseInt(list[1],10);
      while(i<lines.length){
        const item=lines[i].match(listPattern);
        if(!item||/\d/.test(item[1])!==ordered)break;
        const li=document.createElement('li');inline(li,item[2]);group.append(li);i++;
      }
      output.append(group);
    }else{
      const paragraph=document.createElement('p');
      const content=[line];i++;
      while(lines[i]?.trim()&&!headingPattern.test(lines[i])&&!listPattern.test(lines[i])&&!tableAt(i))
        content.push(lines[i++]);
      inline(paragraph,content.join(' '));output.append(paragraph);
    }
  }
  return output;
}
