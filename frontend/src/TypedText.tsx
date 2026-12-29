import {Suspense,lazy,memo,useEffect,useRef} from 'react';
import {draftStreamStore,useStreamText,type StreamStore} from './streamStore';

// Lazy-load Markdown from Blocks so Vite keeps react-markdown, KaTeX, and highlight.js
// out of the initial entry chunk.
const LazyMarkdown=lazy(()=>import('./Blocks').then(module=>({default:module.Markdown})));

// Renders live streaming answer text directly from the external streamStore (0 ms token #1,
// adaptive 33/100/200 ms batching) using block-split memoized Markdown without a 60Hz timer.
export const TypedText=memo(function TypedText({
  text,
  store=draftStreamStore,
}:{
  text?:string;
  store?:StreamStore;
}){
  const streamed=useStreamText(store);
  const content=streamed||text||'';
  const hasContent=content.length>0;
  const hostRef=useRef<HTMLDivElement>(null);

  useEffect(()=>{
    if(!hasContent)return;
    const node=hostRef.current;
    if(!node||typeof IntersectionObserver!=='function')return;
    const observer=new IntersectionObserver(
      entries=>{
        const entry=entries[0];
        if(entry)store.setVisible(entry.isIntersecting);
      },
      {threshold:0},
    );
    observer.observe(node);
    return()=>{observer.disconnect();};
  },[store,hasContent]);

  if(!hasContent)return null;
  return <div ref={hostRef} className="typed-text">
    <Suspense fallback={<div className="markdown"><p>{content}</p></div>}>
      <LazyMarkdown text={content}/>
    </Suspense>
  </div>;
});
