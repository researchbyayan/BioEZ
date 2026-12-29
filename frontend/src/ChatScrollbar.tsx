import {memo,useCallback,useEffect,useRef,useState,type RefObject} from 'react';

// The chat's scrollbar is also its jump-to-latest control: when newer content is below, the thumb
// carries a double chevron. Click the chevrons, double-click the thumb or flick it down to snap to
// the latest message.
export const ChatScrollbar=memo(function ChatScrollbar({target,onLatest}:{target:RefObject<HTMLDivElement|null>;onLatest:()=>void}){
  const track=useRef<HTMLDivElement>(null);
  const [thumb,setThumb]=useState({top:0,height:0,scrollable:false});
  const [box,setBox]=useState({top:0,height:0});
  // Measured here, not from scroll events, so a long chat opened at its top shows the cap too.
  const [isPinned,setIsPinned]=useState(true);
  const drag=useRef<{y:number;top:number;lastY:number;lastT:number;speed:number}|null>(null);
  // The bar rests hidden; scrolling, hovering the track or dragging brings it back for a moment.
  const [awake,setAwake]=useState(false);
  const sleep=useRef(0);
  const wake=useCallback(()=>{
    setAwake(true);
    clearTimeout(sleep.current);
    sleep.current=window.setTimeout(()=>{if(!drag.current)setAwake(false);},1200);
  },[]);

  useEffect(()=>{
    const element=target.current;
    if(!element)return;
    element.style.overflowAnchor=isPinned?'none':'auto';
    return()=>{element.style.overflowAnchor='';};
  },[target,isPinned]);

  useEffect(()=>{
    const element=target.current;
    if(!element)return;
    let frame=0;
    let observedChild:Element|null=null;

    const measure=()=>{
      if(frame)return;
      frame=requestAnimationFrame(()=>{
        frame=0;
        const room=track.current?.clientHeight||0;
        const {scrollTop,scrollHeight,clientHeight}=element;
        const scrollable=scrollHeight>clientHeight+1;
        // The thumb is drawn at 80% of its proportional length, so it reads as a handle rather than a slab.
        const height=scrollable?Math.max(16,0.8*room*clientHeight/scrollHeight-12):room;
        const top=scrollable?(room-height)*scrollTop/(scrollHeight-clientHeight):0;
        setThumb(previous=>previous.top===top&&previous.height===height&&previous.scrollable===scrollable?previous:{top,height,scrollable});
        const pinned=scrollHeight-scrollTop-clientHeight<100;
        setIsPinned(previous=>previous===pinned?previous:pinned);
        // The bar spans exactly the scrolling area, whatever sits below it.
        const nextBox={top:element.offsetTop+10,height:Math.max(0,clientHeight-20)};
        setBox(previous=>previous.top===nextBox.top&&previous.height===nextBox.height?previous:nextBox);
      });
    };

    const resize=new ResizeObserver(()=>{
      const first=element.firstElementChild;
      if(first&&first!==observedChild){
        if(observedChild)resize.unobserve(observedChild);
        observedChild=first;
        resize.observe(first);
      }
      measure();
    });
    resize.observe(element);
    if(element.firstElementChild){
      observedChild=element.firstElementChild;
      resize.observe(observedChild);
    }

    const onScroll=()=>{
      wake();
      measure();
    };
    measure();
    element.addEventListener('scroll',onScroll,{passive:true});
    return()=>{
      cancelAnimationFrame(frame);
      clearTimeout(sleep.current);
      element.removeEventListener('scroll',onScroll);
      resize.disconnect();
    };
  },[target,wake]);

  const moveTo=(top:number)=>{
    const element=target.current,room=track.current?.clientHeight||0;
    if(!element||room<=thumb.height)return;
    element.scrollTop=Math.max(0,Math.min(1,top/(room-thumb.height)))*(element.scrollHeight-element.clientHeight);
  };

  return <div className={'chat-scrollbar'+(thumb.scrollable?'':' idle')+(isPinned?'':' has-more')+(awake?' awake':'')} aria-hidden={!thumb.scrollable} style={{top:box.top,height:box.height}}>
    <div ref={track} className="chat-scrollbar-track" onPointerEnter={wake} onPointerDown={event=>{if(event.target!==event.currentTarget)return;const rect=event.currentTarget.getBoundingClientRect();moveTo(event.clientY-rect.top-thumb.height/2);}}>
      <div className="chat-scrollbar-thumb" style={{top:thumb.top,height:thumb.height}}
        onDoubleClick={()=>{if(!isPinned)onLatest();}}
        onPointerDown={event=>{if((event.target as HTMLElement).closest('.chat-scrollbar-latest'))return;event.currentTarget.setPointerCapture(event.pointerId);drag.current={y:event.clientY,top:thumb.top,lastY:event.clientY,lastT:event.timeStamp,speed:0};}}
        onPointerMove={event=>{const d=drag.current;if(!d)return;const dt=Math.max(1,event.timeStamp-d.lastT);d.speed=(event.clientY-d.lastY)/dt;d.lastY=event.clientY;d.lastT=event.timeStamp;moveTo(d.top+event.clientY-d.y);}}
        onPointerUp={()=>{const d=drag.current;drag.current=null;wake();if(d&&d.speed>1.2&&!isPinned)onLatest();}}
        onPointerCancel={()=>{drag.current=null;wake();}}>
        {/* A downward flick (over ~1.2 px/ms) also snaps to the latest message. */}
        <button type="button" className="chat-scrollbar-latest" aria-label="Scroll to latest message" title="Scroll to latest message (or double-click the bar)" tabIndex={isPinned?-1:0} onClick={onLatest}><i className="fas fa-angle-double-down" aria-hidden="true"/></button>
      </div>
    </div>
  </div>;
});
