// Recover tables whose row newlines were omitted, or multi-row pipe tables missing a header separator.
// Ordinary prose pipes, code and already well-formed tables are left alone.
const SEP_ROW=/^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$/;
const PIPE_ROW=/^\s*\|.+\|\s*$/;
const maskCode=(line:string)=>line.replace(/`[^`\n]*`/g,'x');
const colCount=(line:string)=>maskCode(line).trim().replace(/^\|/,'').replace(/\|$/,'').split('|').length;

export function markdownTables(text:string){
  return text.split(/(```[\s\S]*?(?:```|$))/g).map((part,index)=>{
    if(index%2)return part;
    const expanded=part.split('\n').map(line=>{
      const plain=maskCode(line);
      if(!/^\s*\|/.test(plain)||!/\|\s*:?-{3,}:?\s*\|(?:\s*:?-{3,}:?\s*\|)+/.test(plain))return line;
      return line.split(/(`[^`\n]*`)/g).map((seg,i)=>i%2?seg:seg.replace(/\|[ \t]*\|/g,'|\n|')).join('');
    }).join('\n');
    const lines=expanded.split('\n');
    const out:string[]=[];
    for(let i=0;i<lines.length;){
      if(PIPE_ROW.test(maskCode(lines[i]))){
        let j=i;
        while(j<lines.length&&PIPE_ROW.test(maskCode(lines[j])))j++;
        const block=lines.slice(i,j);
        const cols=colCount(block[0]);
        if(block.length>=2&&cols>=2&&!SEP_ROW.test(maskCode(block[1]))&&block.every(row=>colCount(row)===cols)){
          out.push(block[0],`|${Array(cols).fill('---').join('|')}|`,...block.slice(1));
        }else{
          out.push(...block);
        }
        i=j;
      }else{
        out.push(lines[i++]);
      }
    }
    return out.join('\n');
  }).join('');
}
