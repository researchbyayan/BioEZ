import {References} from './References';
import {sharedRead} from './sharedRead';
import {TypedText} from './TypedText';
import {draftStreamStore} from './streamStore';
import {composerSuggestion,cleanSuggestion} from './suggest';
import {plainMath} from './scripts';
import {Fragment,forwardRef,lazy,memo,Suspense,useCallback,useEffect,useImperativeHandle,useMemo,useRef,useState,type CSSProperties} from 'react';
const DiagramLibrary=lazy(()=>import('./DiagramExplorer').then(m=>({default:m.DiagramLibrary})));
import {createPortal} from 'react-dom';
import {Logo} from './Logo';
import {Dialog} from './Dialog';
import {COMMAND_NAMES,COMMAND_PLACEHOLDERS,commandQuery,removeCommandQuery} from './commands';
import {UserMessage,splitReply,plainQuote} from './UserMessage';
import {RenderBoundary} from './RenderBoundary';
import {imageDimensions,MAX_IMAGE_BYTES,MAX_IMAGE_EDGE} from '../../shared/image-input.mjs';
const AnswerBlocks=lazy(()=>import('./Blocks').then(module=>({default:module.AnswerBlocks})));
const About=lazy(()=>import('./About'));
const Settings=lazy(()=>import('./Settings').then(module=>({default:module.Settings})));
const ReviewScreen=lazy(()=>import('./ReviewScreen').then(module=>({default:module.ReviewScreen})));
const DiagramQuiz=lazy(()=>import('./DiagramQuiz').then(module=>({default:module.DiagramQuiz})));
const ProgressPage=lazy(()=>import('./ProgressPage'));
const HomeStart=lazy(()=>import('./HomeStart'));
const GuideMePanel=lazy(()=>import('./TutorBar').then(module=>({default:module.GuideMePanel})));
import {answerText} from './answer';
import {BugButton,openBugReport,visitedPage} from './BugButton';
import {LEVELS,saveLevel,storedLevel,type Level} from './levels';
import {LevelChooser} from './LevelChooser';
import {SignIn} from './SignIn';
import {AboutYou} from './AboutYou';
import {AccountDialog} from './AccountDialog';
import {LegalModal} from './LegalModal';
import {LEGAL_VERSION} from './legal';
import {loadFolders,saveFolders,type FolderData} from './chatFolders';
import {startVoiceRecording,type VoiceRecorder} from './recorder';
import {GlassEdges,storedGlassMode,type GlassMode} from './GlassEdges';
import {Wordmark} from './Wordmark';
import {UpdateCard} from './UpdateCard';
import {ChatScrollbar} from './ChatScrollbar';
import {HeroWord} from './HeroWord';
import {DesktopPromo} from './DesktopPromo';
import {errorMessage} from './errors';
import type {Block,ConfigState,Conversation,ImageAttachment,Message,UserContent,UserProfile,WhisperStatus} from './types';

const userContent=(message:Message):UserContent=>typeof message.content==='string'?{text:message.content,images:[]}:message.content as UserContent;
const historyGroup=(chat:Conversation)=>chat.archived?'Archived':chat.pinned?'Pinned':new Date(chat.updated).toDateString()===new Date().toDateString()?'Today':Date.now()-new Date(chat.updated).getTime()<7*86400000?'Previous 7 days':'Earlier';
const SLASH_COMMANDS:[string,string][]=[['/versus','Compare two things side by side'],['/stepbystep','Numbered steps, one drawing or equation each'],['/practice','One exam-style question, answer hidden'],['/calc','Worked calculation with units checked']];

const onWeb=window.bioez?.platform==='web';
const TOUCH=typeof matchMedia==='function'&&matchMedia('(pointer:coarse)').matches;
const DRAFT_SAVE_DEBOUNCE_MS=250;

interface MessageRowProps {
  message:Message;
  messageIndex:number;
  busy:boolean;
  isCopied:boolean;
  pendingStatus:string;
  hasPublikPlan:boolean;
  onEdit:(message:Message)=>void;
  onPreview:(image:ImageAttachment)=>void;
  onChoice:(text:string)=>void;
  onReply:(message:Message)=>void;
  onCopy:(message:Message)=>void;
  onRetry:(index:number)=>void;
  onEditPrevious:(index:number)=>void;
  onOpenModel:()=>void;
  onPublikPlan:()=>void;
}

const MessageRow=memo(function MessageRow({
  message,
  messageIndex,
  busy,
  isCopied,
  pendingStatus,
  hasPublikPlan,
  onEdit,
  onPreview,
  onChoice,
  onReply,
  onCopy,
  onRetry,
  onEditPrevious,
  onOpenModel,
  onPublikPlan,
}:MessageRowProps){
  const rawBlocks=message.role==='assistant'?(message.content as Block[]):null;
  const normalizedBlocks=useMemo(()=>{
    if(!rawBlocks||rawBlocks.length===0)return rawBlocks;
    if(!rawBlocks.some(block=>block.type==='error'))return rawBlocks;
    return rawBlocks.map(block=>block.type==='error'?{...block,text:errorMessage(block.text)}:block);
  },[rawBlocks]);
  const isPending=message.id==='pending-assistant';
  const hasBlocks=!!normalizedBlocks&&normalizedBlocks.length>0;
  const allErrors=!!rawBlocks&&rawBlocks.length>0&&rawBlocks.every(block=>block.type==='error');
  const hasNonError=!!rawBlocks&&rawBlocks.some(block=>block.type!=='error');
  const publikOut=!!rawBlocks&&rawBlocks.some(block=>block.type==='error'&&/publik use has run out/.test(block.text));
  const handleEdit=useCallback(()=>onEdit(message),[onEdit,message]);

  return <article data-message-id={message.id} data-pending-answer={isPending} className={'message '+message.role}>
    <div className="message-body">
      {message.role==='user'?<UserMessage message={message} busy={busy} onEdit={handleEdit} onPreview={onPreview}/>:<>
        <RenderBoundary key={message.id}><Suspense fallback={isPending&&busy?null:<div className="generating" role="status">Loading saved answer…</div>}><div className="answer-flow">
          {!hasBlocks&&(isPending||message.draft)&&<TypedText text={message.draft}/>}
          {hasBlocks&&<AnswerBlocks blocks={normalizedBlocks!} onChoice={onChoice}/>}
        </div></Suspense></RenderBoundary>
        {!busy&&allErrors&&<div className="error-actions">{publikOut&&hasPublikPlan&&<button onClick={onPublikPlan}>Get a Plan</button>}<button onClick={onOpenModel}>Model Settings</button><button onClick={()=>onEditPrevious(messageIndex)}>Edit Question</button><button onClick={()=>onRetry(messageIndex)}><i className="fas fa-redo" aria-hidden="true"/>Retry Answer</button></div>}
        {hasNonError&&<div className="answer-actions"><button type="button" aria-label="Reply to this answer" title="Reply" onClick={()=>onReply(message)}><i className="fas fa-reply" aria-hidden="true"/></button><button className="copy-answer" aria-label="Copy answer" title={isCopied?'Copied':'Copy answer'} onClick={()=>onCopy(message)}><i className={'far '+(isCopied?'fas fa-check':'fa-copy')} aria-hidden="true"/></button>{!busy&&<button aria-label="Retry answer" title="Generate another answer" onClick={()=>onRetry(messageIndex)}><i className="fas fa-redo" aria-hidden="true"/></button>}{message.response_style&&<span className="answer-mode" title="Answer style for this reply">{{balanced:'Explain',concise:'Quick Answer',tutor:'Step-by-step',mechanism:'Explain'}[message.response_style]}</span>}<References blocks={rawBlocks!}/></div>}
      </>}
      {isPending&&busy&&<p className="answer-status" role="status">{pendingStatus||'Working…'}</p>}
    </div>
  </article>;
});

interface MessageListProps {
  messages:Message[];
  busy:boolean;
  copied:string;
  status:string;
  hasPublikPlan:boolean;
  endRef:React.RefObject<HTMLDivElement|null>;
  onEdit:(message:Message)=>void;
  onPreview:(image:ImageAttachment)=>void;
  onChoice:(text:string)=>void;
  onReply:(message:Message)=>void;
  onCopy:(message:Message)=>void;
  onRetry:(index:number)=>void;
  onEditPrevious:(index:number)=>void;
  onOpenModel:()=>void;
  onPublikPlan:()=>void;
}

const MessageList=memo(function MessageList({
  messages,
  busy,
  copied,
  status,
  hasPublikPlan,
  endRef,
  onEdit,
  onPreview,
  onChoice,
  onReply,
  onCopy,
  onRetry,
  onEditPrevious,
  onOpenModel,
  onPublikPlan,
}:MessageListProps){
  return <div className="messages">
    {messages.map((message,messageIndex)=><MessageRow
      key={message.id}
      message={message}
      messageIndex={messageIndex}
      busy={busy}
      isCopied={copied===message.id}
      pendingStatus={message.id==='pending-assistant'&&busy?status:''}
      hasPublikPlan={hasPublikPlan}
      onEdit={onEdit}
      onPreview={onPreview}
      onChoice={onChoice}
      onReply={onReply}
      onCopy={onCopy}
      onRetry={onRetry}
      onEditPrevious={onEditPrevious}
      onOpenModel={onOpenModel}
      onPublikPlan={onPublikPlan}
    />)}
    <div ref={endRef}/>
  </div>;
});

interface ComposerHandle {
  getInput:()=>string;
  setInput:(value:string)=>void;
  restoreInput:(fallback:string)=>void;
  appendInput:(text:string)=>void;
  focus:()=>void;
  expandAndFocus:()=>void;
}

interface ComposerBoxProps {
  cid:string|null;
  showingWelcome:boolean;
  hasMessages:boolean;
  composerDocked:boolean;
  replyTarget:{id:string;text:string}|null;
  editing:Message|null;
  images:ImageAttachment[];
  imageSupport:ConfigState['image_support'];
  configModel:string|undefined;
  trialLeft:number|null;
  busy:boolean;
  here:boolean;
  slash:string;
  answerStyle:'balanced'|'concise';
  suggestion:string|undefined;
  error:string;
  whisperAvailable:boolean;
  whisperPhase:NonNullable<WhisperStatus['state']>;
  whisperBusy:boolean;
  whisperPercent:number|undefined;
  whisperMessage:string|undefined;
  whisperBannerDismissed:boolean;
  voiceState:'idle'|'recording'|'transcribing';
  onDraftTextChange:(text:string)=>void;
  onSlashChange:(slash:string)=>void;
  onAnswerStyleChange:(style:'balanced'|'concise')=>void;
  onClearEditing:()=>void;
  onClearReply:()=>void;
  onAutoReply:(areaRect:DOMRect)=>void;
  onEditLastQuestion:()=>void;
  onRemoveImage:(index:number)=>void;
  onPickImage:()=>void;
  onIntakeFiles:(files:File[])=>void;
  onOpenModel:()=>void;
  onSend:(text:string)=>void;
  onCancel:()=>void;
  onToggleVoice:()=>void;
  onCancelWhisper:()=>void;
  onStartWhisper:()=>void;
  onDismissWhisper:()=>void;
}

const ComposerBox=memo(forwardRef<ComposerHandle,ComposerBoxProps>(function ComposerBox({
  cid,
  showingWelcome,
  hasMessages,
  composerDocked,
  replyTarget,
  editing,
  images,
  imageSupport,
  configModel,
  trialLeft,
  busy,
  here,
  slash,
  answerStyle,
  suggestion,
  error,
  whisperAvailable,
  whisperPhase,
  whisperBusy,
  whisperPercent,
  whisperMessage,
  whisperBannerDismissed,
  voiceState,
  onDraftTextChange,
  onSlashChange,
  onAnswerStyleChange,
  onClearEditing,
  onClearReply,
  onAutoReply,
  onEditLastQuestion,
  onRemoveImage,
  onPickImage,
  onIntakeFiles,
  onOpenModel,
  onSend,
  onCancel,
  onToggleVoice,
  onCancelWhisper,
  onStartWhisper,
  onDismissWhisper,
},ref){
  const [input,setInput]=useState(()=>localStorage.getItem('bioez-draft')||'');
  const inputRef=useRef(input);
  inputRef.current=input;
  const [caret,setCaret]=useState(0);
  const [menuDismissed,setMenuDismissed]=useState(false);
  const [composerMenu,setComposerMenu]=useState(false);
  const [toolsPlacement,setToolsPlacement]=useState({below:false,room:380});
  const [composerCompact,setComposerCompact]=useState(true);
  const composer=useRef<HTMLTextAreaElement>(null);
  const composerArea=useRef<HTMLDivElement>(null);
  const composerNear=useRef(false);
  const pillHoverTimer=useRef<ReturnType<typeof setTimeout>|undefined>(undefined);
  const compactClickBounds=useRef<DOMRect|null>(null);
  const composerCollapseTimer=useRef<ReturnType<typeof setTimeout>|undefined>(undefined);
  const focusOnOpen=useRef(false);
  const lastTap=useRef(-1000);
  const prevLenRef=useRef(input.length);
  const prevNewlinesRef=useRef(0);

  useImperativeHandle(ref,()=>({
    getInput:()=>inputRef.current,
    setInput:(value:string)=>{inputRef.current=value;setInput(value);},
    restoreInput:(fallback:string)=>{setInput(current=>current||fallback);},
    appendInput:(text:string)=>{setInput(prev=>(prev?prev+' ':'')+text);},
    focus:()=>{composer.current?.focus();},
    expandAndFocus:()=>{setComposerCompact(false);composer.current?.focus();},
  }),[]);

  useEffect(()=>()=>clearTimeout(pillHoverTimer.current),[]);
  useEffect(()=>{setComposerMenu(false);},[cid]);

  // Debounce localStorage draft persistence by 250 ms while keeping in-memory draft ref synced immediately.
  useEffect(()=>{
    onDraftTextChange(input);
    const timer=window.setTimeout(()=>{
      try{localStorage.setItem('bioez-draft',input);}catch{}
    },DRAFT_SAVE_DEBOUNCE_MS);
    return()=>clearTimeout(timer);
  },[input,onDraftTextChange]);
  useEffect(()=>{
    const flushDraft=()=>{try{localStorage.setItem('bioez-draft',inputRef.current);}catch{}};
    window.addEventListener('beforeunload',flushDraft);
    window.addEventListener('pagehide',flushDraft);
    return()=>{window.removeEventListener('beforeunload',flushDraft);window.removeEventListener('pagehide',flushDraft);flushDraft();};
  },[]);

  // Grow textarea without forcing a '0px' reflow on every forward keystroke; only collapse to measure on shrink.
  useEffect(()=>{
    const element=composer.current;
    if(!element)return;
    const newlines=(input.match(/\n/g)||[]).length;
    if(!input){
      element.style.height='44px';
    }else{
      const shrinking=input.length<prevLenRef.current||newlines<prevNewlinesRef.current;
      if(shrinking){
        element.style.height='0px';
        element.style.height=Math.min(180,Math.max(44,element.scrollHeight))+'px';
      }else if(element.scrollHeight>element.clientHeight){
        element.style.height=Math.min(180,Math.max(44,element.scrollHeight))+'px';
      }
    }
    prevLenRef.current=input.length;
    prevNewlinesRef.current=newlines;
  },[input]);

  useEffect(()=>{
    if(!composerMenu)return;
    const outside=(event:PointerEvent)=>{if(!composerArea.current?.contains(event.target as Node))setComposerMenu(false);};
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'){setComposerMenu(false);composer.current?.focus();}};
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);
    return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);};
  },[composerMenu]);

  useEffect(()=>{if(!composerCompact&&focusOnOpen.current){focusOnOpen.current=false;composer.current?.focus({preventScroll:true});}},[composerCompact]);

  useEffect(()=>{
    const area=composerArea.current,main=area?.parentElement;
    if(!area||!main)return;
    let compactHeight=0;
    const measure=()=>{
      const height=area.getBoundingClientRect().height;
      if(area.classList.contains('composer-compact'))compactHeight=height;
      const lift=Math.max(0,-parseFloat(area.style.getPropertyValue('--floating-y')||'0'));
      area.style.setProperty('--expansion-offset',`${Math.min(Math.max(0,height-(compactHeight||height)),lift)}px`);
      main.style.setProperty('--composer-clearance',`${Math.ceil(height)+30}px`);
    };
    const observer=new ResizeObserver(measure);observer.observe(area);measure();
    return()=>{observer.disconnect();main.style.removeProperty('--composer-clearance');};
  },[]);

  useEffect(()=>{
    if(showingWelcome)return;
    let frame=0;let pointer={x:0,y:0,onControls:false};
    const check=()=>{
      frame=0;const area=composerArea.current;if(!area)return;
      const r=area.getBoundingClientRect();
      if(area.classList.contains('composer-compact'))compactClickBounds.current=r;
      // The visible pill handles its own hover; expanded boxes retain proximity behavior.
      if(area.classList.contains('composer-floating')&&area.classList.contains('composer-compact'))return;
      const formBottom=area.querySelector('form')?.getBoundingClientRect().bottom??r.bottom;
      const near=pointer.x>=r.left-30&&pointer.x<=r.right+30&&pointer.y>=r.top-65&&pointer.y<=Math.min(r.bottom+30,formBottom);
      composerNear.current=near;clearTimeout(composerCollapseTimer.current);
      if(pointer.onControls)return;
      if(near||area.contains(document.activeElement))setComposerCompact(false);
      else composerCollapseTimer.current=setTimeout(()=>setComposerCompact(true),220);
    };
    const retainTypingTarget=(event:PointerEvent)=>{
      const r=compactClickBounds.current,target=event.target as HTMLElement;
      if(!r||!composerNear.current||target.closest('button,select,input,a,textarea,[role="menu"]'))return;
      if(event.clientX>=r.left+45&&event.clientX<=r.right&&event.clientY>=r.top&&event.clientY<=r.bottom){
        event.preventDefault();composer.current?.focus({preventScroll:true});setComposerCompact(false);
      }
    };
    document.addEventListener('pointerdown',retainTypingTarget,true);
    const proximity=(event:PointerEvent)=>{pointer={x:event.clientX,y:event.clientY,onControls:!!(event.target as HTMLElement).closest('.composer-side-controls')};if(!frame)frame=requestAnimationFrame(check);};
    document.addEventListener('pointermove',proximity,{passive:true});
    return()=>{cancelAnimationFrame(frame);clearTimeout(composerCollapseTimer.current);document.removeEventListener('pointermove',proximity);document.removeEventListener('pointerdown',retainTypingTarget,true);};
  },[showingWelcome]);

  const query=!menuDismissed?commandQuery(input,caret):undefined;
  const slashMatches=query?SLASH_COMMANDS.filter(([name])=>name.slice(1).startsWith(query.query)):[];
  const chooseSlash=(name:string)=>{
    if(!query)return;
    onSlashChange(name);
    setInput(removeCommandQuery(input,query));
    setMenuDismissed(true);
    requestAnimationFrame(()=>{composer.current?.focus();composer.current?.setSelectionRange(query.start,query.start);});
  };
  const takeSuggestion=()=>{if(!input&&suggestion)setInput(suggestion);};
  const tapComposer=(event:React.TouchEvent)=>{
    const second=event.timeStamp-lastTap.current<400;
    lastTap.current=!second&&event.target===composer.current?event.timeStamp:-1000;
    if(second&&!input&&suggestion){event.preventDefault();takeSuggestion();composer.current?.focus();}
  };
  const imageToolsAction=<button type="button" role="menuitem" className="slash-command image-menu-action" onMouseDown={event=>event.preventDefault()} onClick={()=>{setComposerMenu(false);onPickImage();}}><b><i className="far fa-image" aria-hidden="true"/> Add Image</b><span>PNG, JPEG, WebP</span></button>;

  return <div ref={composerArea} onTouchEndCapture={tapComposer} className={'composer-area'+(composerCompact&&!showingWelcome?' composer-compact':'')+(!composerDocked?' composer-floating':'')+(replyTarget?' composer-reply':'')} onFocusCapture={()=>{clearTimeout(composerCollapseTimer.current);setComposerCompact(false);}} onBlurCapture={()=>{clearTimeout(composerCollapseTimer.current);composerCollapseTimer.current=setTimeout(()=>{if(!composerNear.current&&!composerArea.current?.contains(document.activeElement))setComposerCompact(true);},250);}}>
    {!composerDocked&&composerCompact&&hasMessages&&<button type="button" className="composer-resting-trigger" aria-label="Open message box" onPointerEnter={()=>{composerNear.current=true;clearTimeout(composerCollapseTimer.current);clearTimeout(pillHoverTimer.current);composerArea.current?.classList.add('composer-charging');pillHoverTimer.current=setTimeout(()=>{composerArea.current?.classList.remove('composer-charging');setComposerCompact(false);},650);}} onPointerLeave={()=>{clearTimeout(pillHoverTimer.current);composerArea.current?.classList.remove('composer-charging');}} onPointerDown={event=>{event.preventDefault();clearTimeout(pillHoverTimer.current);composerNear.current=true;focusOnOpen.current=true;setComposerCompact(false);}} onClick={()=>{focusOnOpen.current=true;setComposerCompact(false);composer.current?.focus({preventScroll:true});}}/>}
    {error&&<div className="notice error" role="alert">{error}</div>}
    {(whisperBusy||(whisperPhase==='error'&&!whisperBannerDismissed))&&<div className={'whisper-status-bar'+(whisperPhase==='error'?' is-error':'')} role={whisperPhase==='error'?'alert':'status'}>
      <span>{whisperPhase==='downloading'
        ?(typeof whisperPercent==='number'&&Number.isFinite(whisperPercent)?`Downloading speech model (${Math.round(whisperPercent)}%)`:'Downloading speech model...')
        :whisperPhase==='unpacking'
          ?'Preparing speech model...'
          :whisperPhase==='checking'
            ?'Checking speech model...'
            :(whisperMessage||'Could not download the speech model. Check your connection and try again.')}</span>
      <span className="whisper-status-actions">
        {whisperBusy&&<button type="button" className="compact-action" onClick={onCancelWhisper}>Cancel</button>}
        {whisperPhase==='error'&&<>
          <button type="button" className="compact-action" onClick={onStartWhisper}>Retry</button>
          <button type="button" className="compact-action" onClick={onDismissWhisper}>Dismiss</button>
        </>}
      </span>
    </div>}
    <form onClick={event=>{if(!(event.target as HTMLElement).closest('button,select,input,textarea,a,[role="menu"]'))composer.current?.focus({preventScroll:true});}} className={'composer'+(editing||replyTarget?' composer-context':'')} onDragOver={event=>{if(event.dataTransfer.types.includes('Files'))event.preventDefault();}} onDrop={event=>{event.preventDefault();onIntakeFiles(Array.from(event.dataTransfer.files));}} onPaste={event=>{const files=Array.from(event.clipboardData.files);if(files.length){event.preventDefault();onIntakeFiles(files);}}} onSubmit={event=>{event.preventDefault();onSend(inputRef.current);}}>
      {composerMenu&&<div className={'slash-menu composer-mini-menu'+(toolsPlacement.below?' tools-below':'')} style={{...(toolsPlacement.below?{top:'calc(100% + 6px)',bottom:'auto'}:{}),maxHeight:toolsPlacement.room}} role="menu" aria-label="Chat tools">{toolsPlacement.below&&imageToolsAction}{SLASH_COMMANDS.map(([name,about])=><button type="button" role="menuitem" className="slash-command" key={name} onMouseDown={event=>event.preventDefault()} onClick={()=>{onSlashChange(name);setComposerMenu(false);composer.current?.focus();}}><b>{name}</b><span>{about}</span></button>)}{!toolsPlacement.below&&imageToolsAction}</div>}
      {(editing||replyTarget)&&<div className="composer-context-header"><i className={'fas '+(editing?'fa-pen':'fa-reply')} aria-hidden="true"/><span>{editing?'Editing an earlier question. Sending replaces it and the answers after it.':'Follow-up on: '+plainQuote(replyTarget!.text)}</span><button className="context-close" type="button" aria-label={editing?'Cancel editing':'Clear reply context'} title={editing?'Cancel editing':'Exit follow-up'} onClick={()=>{if(editing){setInput('');onClearEditing();}else onClearReply();}}><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" aria-hidden="true"><path d="M7 7l10 10M17 7L7 17"/></svg></button></div>}
      <label className="sr-only" htmlFor="question">Biology Question</label>
      {images.length>0&&<div className="attachment-strip" aria-label="Attached images">{images.map((image,index)=><div className="attachment" key={`${image.name}-${index}`}><img src={image.dataUrl||`data:${image.mime};base64,${image.data}`} alt=""/><button type="button" aria-label={`Remove image ${index+1}`} onClick={()=>onRemoveImage(index)}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17"/></svg></button></div>)}</div>}
      {images.length>0&&imageSupport==='unsupported'&&<p className="image-capability-note">This model is text-only. <button type="button" onClick={onOpenModel}>Set Up Image Reading</button> to use these images.</p>}
      {slashMatches.length>0&&<div className="slash-menu" role="listbox" aria-label="Commands">{slashMatches.map(([name,about])=><button type="button" key={name} className="slash-command" onMouseDown={event=>event.preventDefault()} onClick={()=>chooseSlash(name)}><b>{name}</b><span>{about}</span></button>)}</div>}
      {slash&&<span className="slash-chip">{COMMAND_NAMES[slash]}<button type="button" aria-label={`Remove ${COMMAND_NAMES[slash]}`} onClick={()=>{onSlashChange('');composer.current?.focus();}}><i className="fas fa-times" aria-hidden="true"/></button></span>}
      <textarea ref={composer} id="question" value={input} maxLength={12000} onChange={event=>{const next=event.target.value;
        // A question typed at the bottom of the chat, with the chatbox in place, is a new question, not a follow-up.
        if(!replyTarget&&!composerDocked&&!input.trim()&&next.trim()){
          const box=composerArea.current?.getBoundingClientRect();
          if(box)onAutoReply(box);
        }
        if(!next.trim())onClearReply();
        setInput(next);setCaret(event.target.selectionStart);setMenuDismissed(false);}} onSelect={event=>{const next=event.currentTarget.selectionStart;if(next!==caret){setCaret(next);setMenuDismissed(false);}}} onKeyDown={event=>{if(event.key==='Enter'&&!event.nativeEvent.isComposing&&(event.metaKey||event.ctrlKey||!event.shiftKey)){event.preventDefault();onSend(inputRef.current);}if(event.key==='ArrowUp'&&!input&&!busy){event.preventDefault();onEditLastQuestion();}if(event.key==='Escape'&&slashMatches.length){event.preventDefault();setMenuDismissed(true);}if(event.key==='Backspace'&&!input&&slash){event.preventDefault();onSlashChange('');}if((event.key==='Tab'||event.key==='ArrowRight')&&!input&&suggestion){event.preventDefault();setInput(suggestion);}}} enterKeyHint="send" onDoubleClick={takeSuggestion} placeholder={busy?'Draft your next question while the answer finishes…':suggestion?suggestion+(TOUCH?'   Double-Tap to Use':'   ⇥ Tab'):slash?(COMMAND_PLACEHOLDERS[slash]||'Enter your biology question…'):'Ask anything about biology…'} aria-description={suggestion?'Suggested next question: '+suggestion+'. Press Tab or double-tap to use it.':undefined} rows={2}/>
      <div className="composer-footer">
        <div className="composer-tools"><button className="attach-button" type="button" disabled={busy||images.length>=4} onClick={()=>{const r=composerArea.current?.getBoundingClientRect();if(r){const above=r.top-16,below=window.innerHeight-r.bottom-16;const down=above<360&&below>above;setToolsPlacement({below:down,room:Math.max(80,Math.min(380,down?below:above))});}setComposerMenu(value=>!value);}} aria-label="Chat tools" aria-expanded={composerMenu} title="Commands and images"><i className="fas fa-plus" aria-hidden="true"/></button><select className="answer-style" aria-label="Answer style" title="Choose how the next answer is explained" disabled={busy} value={answerStyle} onChange={event=>onAnswerStyleChange(event.target.value as 'balanced'|'concise')}><option value="concise">Quick Answer</option><option value="balanced">Explain</option></select></div>
        <span className="send-stack">{whisperAvailable&&<button className={'voice-circle-btn'+(voiceState==='recording'?' recording':'')+(whisperBusy?' downloading':'')} type="button" disabled={(busy&&voiceState!=='recording')||voiceState==='transcribing'} onClick={onToggleVoice} aria-label={whisperBusy?'Cancel speech model download':voiceState==='recording'?'Stop recording':voiceState==='transcribing'?'Transcribing...':'Voice dictation'} aria-pressed={voiceState==='recording'} title={whisperBusy?'Cancel speech model download':whisperPhase==='missing'?'Offline voice dictation (downloads speech model on first use)':'Offline voice dictation (Whisper tiny.en)'}><i className={voiceState==='recording'?'fas fa-stop':voiceState==='transcribing'||whisperBusy?'fas fa-circle-notch fa-spin':'fas fa-microphone'} aria-hidden="true"/></button>}{busy&&!here?<button className="send-button" type="button" disabled title="Another chat is still answering. You can send when it finishes." aria-label="Send question (waiting for the other chat)"><i className="fas fa-arrow-up" aria-hidden="true"/></button>:busy?<button className="send-button stop" type="button" onClick={onCancel} aria-label="Stop generation"><i className="fas fa-stop" aria-hidden="true"/></button>:<button className="send-button" type="submit" disabled={!input.trim()&&!images.length} aria-label="Send question"><i className="fas fa-arrow-up" aria-hidden="true"/></button>}</span>
      </div>
    </form>
    <div className="composer-caption"><span title={configModel}>{configModel||'Choose a model to begin'}</span>{trialLeft===null?<span>AI biology can be wrong. Check important details.</span>:<span className="trial-note"><b>{trialLeft?`${trialLeft} Free Question${trialLeft===1?'':'s'} Left Today`:'No Free Questions Left Today'}</b> · <button type="button" onClick={onOpenModel}>Sign In</button> · Do not include personal information. AI can be wrong.</span>}</div>
  </div>;
}));

export default function App(){
  const [config,setConfig]=useState<ConfigState>({config:null,has_key:false,warning:''});
  const [settings,setSettings]=useState(false);
  const [conversations,setConversations]=useState<Conversation[]>([]);
  const [cid,setCid]=useState<string|null>(null);
  const cidRef=useRef<string|null>(null);
  const activity=useRef(0);
  const submission=useRef<UserContent|null>(null);
  const submissionStarted=useRef(false);
  const [messages,setMessages]=useState<Message[]>([]);
  const messagesRef=useRef<Message[]>(messages);
  messagesRef.current=messages;
  const composerBox=useRef<ComposerHandle>(null);
  const [images,setImages]=useState<ImageAttachment[]>([]);
  const imagesRef=useRef<ImageAttachment[]>(images);
  imagesRef.current=images;
  const [busy,setBusy]=useState(false);
  // The chat whose answer is generating; other chats stay open to browse and start meanwhile.
  const [runCid,setRunCid]=useState<string|null>(null);
  const runActivity=useRef(0);
  // The running answer's chat and messages, kept while other chats are open so it can be shown again.
  const run=useRef<{cid:string|null;messages:Message[];receivedBlock:boolean;receivedDone:boolean}|null>(null);
  const viewingRun=()=>!!run.current&&(activity.current===runActivity.current||(run.current.cid!==null&&cidRef.current===run.current.cid));
  const updateRun=(change:(items:Message[])=>Message[])=>{if(!run.current)return;run.current.messages=change(run.current.messages);if(viewingRun())setMessages(run.current.messages);};
  const [status,setStatus]=useState('');
  const [error,setError]=useState('');
  const [copied,setCopied]=useState('');
  const end=useRef<HTMLDivElement>(null);
  const scroll=useRef<HTMLDivElement>(null);
  const restoreLatest=useRef(false);
  const topbar=useRef<HTMLElement>(null);
  // The centred title may only use the space both sides leave free, so it never runs into the model name or buttons.
  useEffect(()=>{const bar=topbar.current;if(!bar)return;const fit=()=>{const box=bar.getBoundingClientRect(),centre=box.left+box.width/2;let room=box.width/2;
    for(const item of Array.from(bar.children) as HTMLElement[]){if(item.classList.contains('conversation-title'))continue;const r=item.getBoundingClientRect();if(!r.width)continue;room=Math.min(room,r.right<=centre?centre-r.right:r.left>=centre?r.left-centre:0);}
    bar.style.setProperty('--title-room',Math.max(0,2*room-24)+'px');};
    fit();const observer=new ResizeObserver(fit);const watch=()=>{observer.disconnect();observer.observe(bar);for(const item of Array.from(bar.children))observer.observe(item);fit();};watch();
    // Buttons come and go with the open chat; re-measure when they do.
    const changes=new MutationObserver(watch);changes.observe(bar,{childList:true});return()=>{observer.disconnect();changes.disconnect();};},[]);
  const follows=useRef(true);
  const answerAnchor=useRef(false);
  const pinRelease=useRef<(()=>void)|null>(null);
  // Passive scroll listener: tracks pinned state and temporarily pauses backdrop-filter during scroll (restored 200ms after scroll stops).
  useEffect(()=>{
    const element=scroll.current;
    if(!element)return;
    let scrollEndTimer=0;
    const onScroll=()=>{
      follows.current=element.scrollHeight-element.scrollTop-element.clientHeight<100;
      if(!document.documentElement.classList.contains('is-scrolling')){
        document.documentElement.classList.add('is-scrolling');
      }
      clearTimeout(scrollEndTimer);
      scrollEndTimer=window.setTimeout(()=>{
        document.documentElement.classList.remove('is-scrolling');
      },200);
    };
    element.addEventListener('scroll',onScroll,{passive:true});
    return()=>{
      element.removeEventListener('scroll',onScroll);
      clearTimeout(scrollEndTimer);
      document.documentElement.classList.remove('is-scrolling');
    };
  },[]);
  const [search,setSearch]=useState('');
  const [collapsed,setCollapsed]=useState(()=>localStorage.getItem('bioez-sidebar')==='collapsed');
  const [composerDocked,setComposerDocked]=useState(()=>localStorage.getItem('bioez-composer-docked')!=='off');
  const [replyTarget,setReplyTarget]=useState<{id:string;text:string}|null>(null);
  useEffect(()=>{setReplyTarget(null);},[cid]);
  useEffect(()=>{localStorage.setItem('bioez-composer-docked',composerDocked?'on':'off');if(composerDocked)setReplyTarget(null);},[composerDocked]);

  const [nativeFullscreen,setNativeFullscreen]=useState(()=>localStorage.getItem('bioez-native-fullscreen')==='on');
  const [chatMenu,setChatMenu]=useState<string|null>(null);
  const [chatMenuPlace,setChatMenuPlace]=useState<CSSProperties>({});
  const chatMenuRef=useRef<HTMLDivElement>(null);
  // The chat list scrolls and the sidebar footer sits on top of it, so the actions menu is
  // drawn above everything at the trigger's position, opening upwards when space runs out.
  function openChatMenu(id:string,trigger:HTMLElement){
    if(chatMenu===id){setChatMenu(null);return;}
    const r=trigger.getBoundingClientRect(),height=190,left=Math.max(8,Math.min(r.right-190,window.innerWidth-198));
    setChatMenuPlace(r.bottom+height+8<window.innerHeight?{left,top:r.bottom+4}:{left,bottom:window.innerHeight-r.top+4});
    setChatMenu(id);
  }
  const [renaming,setRenaming]=useState<Conversation|null>(null);
  const [deleting,setDeleting]=useState<Conversation|null>(null);
  const [renameTitle,setRenameTitle]=useState('');
  // Background opacity 50-100%; older saved values are clamped into range.
  const [glass,setGlass]=useState(()=>Math.min(100,Math.max(50,Number(localStorage.getItem('bioez-glass')||85))));
  const [appearance,setAppearance]=useState(false);
  const [settingsTab,setSettingsTab]=useState<'general'|'appearance'|'model'|'about'>('general');
  const [followupHints,setFollowupHints]=useState(()=>localStorage.getItem('bioez-followup-hints')!=='off');
  const [reducedTransparency,setReducedTransparency]=useState(false);
  const [archived,setArchived]=useState(false);
  const [searchOpen,setSearchOpen]=useState(false);
  const [results,setResults]=useState<Conversation[]>([]);
  const [searching,setSearching]=useState(false);
  const [searchError,setSearchError]=useState('');
  const [help,setHelp]=useState(false);
  const [preview,setPreview]=useState<ImageAttachment|null>(null);
  const [diagrams,setDiagrams]=useState(false);
  type StudyTab='practice'|'guide'|'diagrams'|'progress';
  const [studyOpen,setStudyOpen]=useState(false);
  const [studyTab,setStudyTab]=useState<StudyTab>('practice');
  const [studyPracticeMode,setStudyPracticeMode]=useState<'review'|'generate'>('review');
  const [studyTopic,setStudyTopic]=useState('');
  const [studySection,setStudySection]=useState<'flashcards'|'quizzes'>('flashcards');
  const [studyLaunchKey,setStudyLaunchKey]=useState(0);
  const [studyRevision,setStudyRevision]=useState(0);
  const openStudy=useCallback((tab:StudyTab='practice',opts?:{topic?:string;mode?:'review'|'generate';section?:'flashcards'|'quizzes'})=>{
    setStudyTab(tab);
    setStudySection(opts?.section||'flashcards');
    setStudyTopic(opts?.topic??'');
    setStudyPracticeMode(opts?.mode??'review');
    setStudyLaunchKey(k=>k+1);
    setStudyOpen(true);
  },[]);
  const studyRequest=useCallback(<T=unknown,>(command:string,payload?:unknown):Promise<T>=>(window.bioez.request as unknown as (cmd:string,body?:unknown)=>Promise<T>)(command,payload),[]);
  const bumpStudyRevision=useCallback(()=>setStudyRevision(r=>r+1),[]);
  // A previously chosen removed style ("tutor", "mechanism") falls back to Explain.
  const [answerStyle,setAnswerStyle]=useState<'balanced'|'concise'>(()=>{const value=localStorage.getItem('bioez-answer-style');return value==='balanced'||value==='mechanism'||value==='tutor'?'balanced':'concise';});
  const [zoom,setZoom]=useState(100);
  const [editing,setEditing]=useState<Message|null>(null);
  const [toast,setToast]=useState<{text:string;undo?:()=>void}|null>(null);
  const drafts=useRef(new Map<string,UserContent>());
  const handleDraftTextChange=useCallback((text:string)=>{
    drafts.current.set(cidRef.current||'new',{text,images:imagesRef.current});
  },[]);
  const menuRef=useRef<HTMLElement>(null);
  const [folderData,setFolderData]=useState<FolderData>(()=>loadFolders(''));
  const {folders,chatFolders}=folderData;
  const setFolders=(update:(value:string[])=>string[])=>setFolderData(prev=>({...prev,folders:update(prev.folders)}));
  const setChatFolders=(update:(value:Record<string,string>)=>Record<string,string>)=>setFolderData(prev=>({...prev,chatFolders:update(prev.chatFolders)}));
  const [activeFolder,setActiveFolder]=useState('');
  const [foldersOpen,setFoldersOpen]=useState(true);
  const [folderDialogOpen,setFolderDialogOpen]=useState(false);
  const [newFolderName,setNewFolderName]=useState('');
  useEffect(()=>saveFolders(folderData),[folderData]);
  const accountKeyRef=useRef('');
  const switchFolders=(key:string)=>{if(key===accountKeyRef.current)return;if(accountKeyRef.current)composerBox.current?.setInput('');accountKeyRef.current=key;setActiveFolder('');setFolderData(loadFolders(key));};
  const addFolder=(rawName:string)=>{const clean=rawName.trim().slice(0,32);if(!clean)return;if(!folders.includes(clean))setFolders(prev=>[...prev,clean]);setFoldersOpen(true);setNewFolderName('');setFolderDialogOpen(false);};
  const removeFolder=(name:string)=>{setFolders(prev=>prev.filter(f=>f!==name));setChatFolders(prev=>{const next={...prev};for(const [k,v] of Object.entries(next))if(v===name)delete next[k];return next;});if(activeFolder===name)setActiveFolder('');};
  const assignFolder=(chatId:string,folder:string)=>{setChatFolders(prev=>{const next={...prev};if(folder)next[chatId]=folder;else delete next[chatId];return next;});setChatMenu(null);};
  const [whisperState,setWhisperState]=useState<WhisperStatus|null>(null);
  const [whisperBannerDismissed,setWhisperBannerDismissed]=useState(false);
  const whisperAutoRecord=useRef(false);
  useEffect(()=>{
    let active=true;
    void window.bioez?.whisperStatus?.().then(s=>{if(active)setWhisperState(s??null);},()=>{if(active)setWhisperState(null);});
    const unsubscribe=window.bioez?.onWhisperStatus?.(next=>{
      if(!active)return;
      setWhisperState(next);
      if(next.state==='downloading'||next.state==='checking'||next.state==='unpacking'||next.state==='error'){
        setWhisperBannerDismissed(false);
      }
    });
    return()=>{active=false;unsubscribe?.();};
  },[]);
  const whisperAvailable=!!whisperState?.available;
  const whisperPhase:NonNullable<WhisperStatus['state']>=whisperState?(whisperState.state??(whisperState.available?'ready':'unavailable')):'unavailable';
  const whisperBusy=whisperPhase==='downloading'||whisperPhase==='checking'||whisperPhase==='unpacking';
  const [voiceState,setVoiceState]=useState<'idle'|'recording'|'transcribing'>('idle');
  const recorderRef=useRef<VoiceRecorder|null>(null);
  const busyRef=useRef(false);
  busyRef.current=busy;
  const startRecording=async()=>{
    if(busyRef.current)return;
    try{
      recorderRef.current=await startVoiceRecording();
      setVoiceState('recording');
    }catch(e){
      setVoiceState('idle');
      setToast({text:errorMessage(e)});
    }
  };
  const startWhisperDownload=async()=>{
    if(!window.bioez?.whisperDownload){
      setToast({text:'Restart BioEZ to download offline dictation.'});
      return;
    }
    setWhisperBannerDismissed(false);
    whisperAutoRecord.current=true;
    setWhisperState(prev=>({available:true,model:prev?.model??null,state:'checking'}));
    try{
      const result=await window.bioez.whisperDownload();
      if(result)setWhisperState(result);
      const nextPhase=result?(result.state??(result.available?'ready':'unavailable')):'error';
      if(nextPhase==='ready'&&whisperAutoRecord.current){
        whisperAutoRecord.current=false;
        await startRecording();
      }else if(nextPhase!=='ready'){
        whisperAutoRecord.current=false;
      }
    }catch(e){
      whisperAutoRecord.current=false;
      setWhisperState(prev=>({available:prev?.available??true,model:prev?.model??null,state:'error',message:errorMessage(e)}));
    }
  };
  const cancelWhisperDownload=async()=>{
    whisperAutoRecord.current=false;
    try{
      const result=await window.bioez?.whisperCancel?.();
      if(result)setWhisperState(result);
      else setWhisperState(prev=>prev?{...prev,state:'missing',percent:undefined,message:undefined}:prev);
    }catch(e){
      setToast({text:errorMessage(e)});
    }
  };
  const toggleVoice=async()=>{
    if(!whisperAvailable||voiceState==='transcribing')return;
    if(whisperBusy){
      await cancelWhisperDownload();
      return;
    }
    if(whisperPhase==='missing'||whisperPhase==='error'){
      await startWhisperDownload();
      return;
    }
    if(voiceState==='recording'){
      const active=recorderRef.current;recorderRef.current=null;
      if(!active){setVoiceState('idle');return;}
      setVoiceState('transcribing');
      try{
        if(!window.bioez.transcribe)throw new Error('Restart BioEZ to use offline dictation.');
        const wav=await active.stop();
        const {text}=await window.bioez.transcribe(wav);
        if(text){composerBox.current?.appendInput(text);requestAnimationFrame(()=>composerBox.current?.focus());}
        else setToast({text:'Didn’t catch any speech. Try speaking a bit closer to the mic.'});
      }catch(e){
        setToast({text:errorMessage(e)});
      }finally{
        setVoiceState('idle');
      }
      return;
    }
    await startRecording();
  };
  useEffect(()=>()=>{recorderRef.current?.cancel();},[]);
  const visibleChats=conversations.filter(chat=>!!chat.archived===archived&&(!activeFolder||chatFolders[chat.id]===activeFolder));
  const refresh=useCallback(async()=>setConversations(await window.bioez.request('listConversations')),[]);
  useEffect(()=>{document.documentElement.dataset.theme='dark';},[]);
  useEffect(()=>{void window.bioez?.appearance?.().then(state=>setReducedTransparency(state.reducedTransparency));},[]);
  useEffect(()=>{drafts.current.set(cid||'new',{text:composerBox.current?.getInput()||'',images});},[images,cid]);
  useEffect(()=>{localStorage.setItem('bioez-sidebar',collapsed?'collapsed':'expanded');},[collapsed]);
  // The most likely next question, shown faded in the empty composer (Tab accepts it).
  const last=messages[messages.length-1];
  useEffect(()=>{localStorage.setItem('bioez-answer-style',answerStyle);},[answerStyle]);
  const [level,setLevel]=useState<Level|null>(storedLevel);
  const [glassMode,setGlassMode]=useState<GlassMode>(storedGlassMode);
  useEffect(()=>{try{localStorage.setItem('bioez-glass-effects',glassMode);}catch{/* per session */}document.documentElement.dataset.glass=glassMode;},[glassMode]);
  const [levelOpen,setLevelOpen]=useState(()=>storedLevel()===null);
  const [googleReady,setGoogleReady]=useState(false);
  const [publikReady,setPublikReady]=useState(window.bioez?.platform!=='web');
  const [signIn,setSignIn]=useState<{googleReady:boolean;canClose?:boolean;error?:string}|null>(null);
  const [accountMethod,setAccountMethod]=useState<'google'|'email'|'publik'|'test'|null>(null);
  const [accountEmail,setAccountEmail]=useState<string|undefined>(undefined);
  const [accountProfile,setAccountProfile]=useState<UserProfile|null>(null);
  const [accountOpen,setAccountOpen]=useState(false);
  const [legalOpen,setLegalOpen]=useState<'terms'|'privacy'|null>(null);
  const [aboutYouOpen,setAboutYouOpen]=useState(false);
  const [aboutYouDismissible,setAboutYouDismissible]=useState(false);
  const [aboutYouName,setAboutYouName]=useState('');
  const [pendingConfig,setPendingConfig]=useState<ConfigState|undefined>(undefined);
  // Free questions before signing in (5 per day). Null once someone is signed in, or when no trial is offered.
  const [trialLeft,setTrialLeft]=useState<number|null>(null);
  const trialLeftRef=useRef<number|null>(null);trialLeftRef.current=trialLeft;
  const googleReadyRef=useRef(false);googleReadyRef.current=googleReady;
  const [serverWaking,setServerWaking]=useState(false);
  const TRIAL_OVER='You have used today’s free questions. Sign in and connect your own AI service, or come back tomorrow.';
  const openModel=useCallback(()=>{
    const left=trialLeftRef.current;
    if(left!==null)setSignIn({googleReady:googleReadyRef.current,canClose:true,error:left?undefined:TRIAL_OVER});
    else setSettings(true);
  },[]);
  const syncAccountInfo=()=>{
    void window.bioez.account?.().then(account=>{
      setGoogleReady(account.google_ready);if(window.bioez.platform==='web')setPublikReady(!!account.publik_ready);
      setAccountMethod(account.method);
      setTrialLeft(account.trial?.left??null);
      switchFolders(account.account_key||'');
      setAccountEmail(account.email);
      if(account.name)setAboutYouName(account.name);
    }).catch(()=>{});
    void window.bioez.getProfile?.().then(profile=>{
      setAccountProfile(profile);
      if(profile){setAboutYouName(profile.name);setLevel(profile.level);saveLevel(profile.level);}
    }).catch(()=>{});
  };
  useEffect(()=>{let active=true;const wakeTimer=onWeb?window.setTimeout(()=>{if(active)setServerWaking(true);},2500):0;void window.bioez.account?.().then(account=>{if(!active)return;clearTimeout(wakeTimer);setServerWaking(false);setGoogleReady(account.google_ready);if(window.bioez.platform==='web')setPublikReady(!!account.publik_ready);setAccountMethod(account.method);switchFolders(account.account_key||'');setAccountEmail(account.email);if(account.name)setAboutYouName(account.name);if(!account.method){const problem=account.expired?'Your session expired. Please sign in again.':window.bioez.takeSignInProblem?.()||undefined;setTrialLeft(account.trial?.left??null);if(!account.trial||problem)setSignIn({googleReady:account.google_ready,error:problem,canClose:!!account.trial});}else{void window.bioez.getProfile?.().then(p=>{if(active)setAccountProfile(p);}).catch(()=>{});if(account.profile_complete===false&&account.method!=='test'){setAboutYouDismissible(false);setAboutYouOpen(true);}}},()=>{if(!active)return;clearTimeout(wakeTimer);setServerWaking(false);setSignIn({googleReady:false,error:'Your sign-in could not be checked. Try signing in again.'});});return()=>{active=false;clearTimeout(wakeTimer);};},[]);
  const signedIn=(state?:ConfigState)=>{setTrialLeft(null);newChat();setStudyOpen(false);setStudyTopic('');setStudyPracticeMode('review');bumpStudyRevision();setConversations([]);void refresh().catch(e=>setError(errorMessage(e)));setSignIn(null);setAccountOpen(false);syncAccountInfo();if(state)setConfig(state);if(window.bioez.getProfile){void window.bioez.getProfile().then(profile=>{setAccountProfile(profile);if(!profile){setPendingConfig(state);setAboutYouDismissible(false);setAboutYouOpen(true);}else{setLevel(profile.level);saveLevel(profile.level);setLevelOpen(false);if(!(state?.ready??state?.has_key))setSettings(true);}},()=>{setPendingConfig(state);setAboutYouDismissible(false);setAboutYouOpen(true);});return;}if(storedLevel()!==null&&!(state?.ready??state?.has_key))setSettings(true);};
  const signedOut=()=>{newChat();switchFolders('');setStudyOpen(false);setStudyTopic('');setStudyPracticeMode('review');bumpStudyRevision();setConversations([]);setAccountOpen(false);setAboutYouOpen(false);setAccountMethod(null);setAccountEmail(undefined);setAccountProfile(null);setAboutYouName('');setSignIn({googleReady});void window.bioez.account?.().then(account=>{if(!account.trial)return;setTrialLeft(account.trial.left);setSignIn(null);void window.bioez.request('getConfig').then(setConfig).catch(()=>{});void refresh().catch(e=>setError(errorMessage(e)));}).catch(()=>{});};
  const aboutYouDone=(profile:UserProfile)=>{setAccountProfile(profile);setAboutYouName(profile.name);setLevel(profile.level);saveLevel(profile.level);setLevelOpen(false);setAboutYouOpen(false);const wasEditing=aboutYouDismissible;setAboutYouDismissible(false);if(wasEditing)return;setPendingConfig(undefined);if(!(config.ready??config.has_key))setSettings(true);};
  const chooseLevel=(value:Level)=>{setLevel(value);saveLevel(value);setLevelOpen(false);};
  const showingWelcome=messages.length===0;
  useEffect(()=>{visitedPage(signIn?'Sign In':settings?'Model & API':appearance?'Settings':diagrams?'Diagram Library':studyOpen?'Study':showingWelcome?'Home':'Chat');},[signIn,settings,appearance,diagrams,studyOpen,showingWelcome]);
  useEffect(()=>{document.documentElement.style.setProperty('--glass-opacity',String(glass/100));document.documentElement.style.setProperty('--glass-blur',`${Math.round(8+(glass-50)*0.48)}px`);localStorage.setItem('bioez-glass',String(glass));},[glass]);
  useEffect(()=>{const key=(event:KeyboardEvent)=>{if((event.metaKey||event.ctrlKey)&&event.shiftKey&&event.key.toLowerCase()==='o'){event.preventDefault();newChat();}if(event.key==='Escape'){setChatMenu(null);setAppearance(false);}if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='k'){event.preventDefault();setSearchOpen(true);}if((event.metaKey||event.ctrlKey)&&event.key==='/'){event.preventDefault();setHelp(value=>!value);}if(onWeb)return;if((event.metaKey||event.ctrlKey)&&(event.key==='='||event.key==='+')){event.preventDefault();void window.bioez.zoom?.('in');}if((event.metaKey||event.ctrlKey)&&event.key==='-'){event.preventDefault();void window.bioez.zoom?.('out');}if((event.metaKey||event.ctrlKey)&&event.key==='0'){event.preventDefault();void window.bioez.zoom?.('reset');}};window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key);},[busy]);
  useEffect(()=>window.bioez.onShellAction?.(action=>{if(action==='new-chat'){newChat();}}),[]);
  useEffect(()=>{if(!chatMenu)return;const close=(event:PointerEvent)=>{if(!menuRef.current?.contains(event.target as Node)&&!chatMenuRef.current?.contains(event.target as Node))setChatMenu(null);};const dismiss=()=>setChatMenu(null);document.addEventListener('pointerdown',close);window.addEventListener('resize',dismiss);document.querySelector('.sidebar nav')?.addEventListener('scroll',dismiss);return()=>{document.removeEventListener('pointerdown',close);window.removeEventListener('resize',dismiss);document.querySelector('.sidebar nav')?.removeEventListener('scroll',dismiss);};},[chatMenu]);
  useEffect(()=>{if(!toast)return;const timer=setTimeout(()=>setToast(null),6000);return()=>clearTimeout(timer);},[toast]);
  useEffect(()=>{
    if(!searchOpen)return;let current=true;
    if(!search.trim()){setResults([]);setSearching(false);setSearchError('');return;}
    setSearching(true);setSearchError('');
    const timer=setTimeout(()=>{void window.bioez.request('searchConversations',search.trim()).then(items=>{if(current)setResults(items);}).catch(e=>{if(current)setSearchError(errorMessage(e));}).finally(()=>{if(current)setSearching(false);});},180);
    return()=>{current=false;clearTimeout(timer);};
  },[search,searchOpen]);
  useEffect(()=>{
    if(!window.bioez){setError('Open BioEZ in Electron with npm run dev. The browser preview cannot access desktop services.');return;}
    let active=true;
    const initialActivity=activity.current;
    const saved=localStorage.getItem('bioez-active-chat');
    void Promise.all([sharedRead('config',()=>window.bioez.request('getConfig')).then(value=>{if(active)setConfig(value);}),sharedRead('startup-history',()=>window.bioez.request('listConversations')).then(items=>{if(active&&activity.current===initialActivity)setConversations(items);})]).then(async()=>{
      if(active&&saved&&activity.current===initialActivity){
        const data=await sharedRead('conversation:'+saved,()=>window.bioez.request('getConversation',saved));
        if(active&&activity.current===initialActivity){restoreLatest.current=true;cidRef.current=saved;setCid(saved);setMessages(data.messages);}
      }
    }).catch(e=>{if(active)setError(errorMessage(e));});
    const unsubscribe=window.bioez.onEvent(event=>{
      if(!active)return;
      if(event.type==='start'){
        submissionStarted.current=true;
        draftStreamStore.clear();
        setRunCid(event.conversation_id!);
        if(run.current)run.current.cid=event.conversation_id!;
        if(activity.current===runActivity.current){cidRef.current=event.conversation_id!;setCid(event.conversation_id!);}
        updateRun(items=>items.map(m=>m.id==='pending-user'?{...m,id:event.user_id!}:m));
        // A new chat belongs in the history as soon as it exists, not when its answer ends.
        void refresh().catch(()=>{});
      }else if(event.type==='status')setStatus(event.message||'');
      else if(event.type==='draft_delta'&&event.delta){
        if(!viewingRun())draftStreamStore.setVisible(false);
        draftStreamStore.pushDelta(event.delta);
      }else if(event.type==='draft'&&event.text){
        if(!viewingRun())draftStreamStore.setVisible(false);
        draftStreamStore.setText(event.text);
      }else if(event.type==='block'&&event.block){
        draftStreamStore.clear();
        if(run.current)run.current.receivedBlock=true;
        updateRun(items=>items.map(m=>m.id==='pending-assistant'?{...m,draft:undefined,content:[...(m.content as Block[]),event.block!]}:m));
      }else if(event.type==='done'){
        draftStreamStore.commit();
        if(run.current)run.current.receivedDone=true;
        updateRun(items=>items.map(message=>message.id==='pending-assistant'?{...message,id:event.message_id||message.id,...(event.follow_ups?.length?{follow_ups:event.follow_ups}:{})}:message));
      }else if(event.type==='error'){if(viewingRun())setError(event.message||'The request failed.');}
      else if(event.type==='finished'){
        const showing=viewingRun(),completedId=run.current?.cid??null;
        const alreadyCommitted=!!(run.current?.receivedBlock&&run.current?.receivedDone);
        draftStreamStore.clear();
        run.current=null;setRunCid(null);
        if(!submissionStarted.current&&submission.current&&activity.current===runActivity.current){const draft=submission.current;composerBox.current?.restoreInput(draft.text);setImages(current=>current.length?current:draft.images);setMessages(items=>items.filter(message=>!message.id.startsWith('pending-')));}
        submission.current=null;
        setBusy(false);setStatus('');
        if(trialLeftRef.current!==null)void window.bioez.account?.().then(account=>{const left=account.trial?.left??null;setTrialLeft(left);if(left===0)setSignIn({googleReady:account.google_ready,canClose:true,error:TRIAL_OVER});}).catch(()=>{});
        void refresh().catch(e=>setError(errorMessage(e)));
        const completedActivity=activity.current;
        if(showing&&completedId&&!alreadyCommitted)void window.bioez.request('getConversation',completedId).then(data=>{if(cidRef.current===completedId&&activity.current===completedActivity)setMessages(data.messages);}).catch(e=>setError(errorMessage(e)));
      }
    });
    return()=>{active=false;unsubscribe();};
  },[refresh]);
  useEffect(()=>{if(cid)localStorage.setItem('bioez-active-chat',cid);else localStorage.removeItem('bioez-active-chat');},[cid]);
  // Restore the latest saved turn, including lazy diagrams, until the user takes control.
  useEffect(()=>{
    if(!restoreLatest.current)return;
    restoreLatest.current=false;
    const viewport=scroll.current,content=viewport?.firstElementChild;
    if(!viewport||!content)return;
    // The pin outlives later message updates (lazy Blocks chunk, diagrams, titles, follow-ups):
    // it lets go 1.5 s after the last size change once lazy answers finish loading (10 s at most),
    // or immediately as soon as the learner scrolls, clicks or types.
    pinRelease.current?.();
    const bottom=()=>{viewport.scrollTop=viewport.scrollHeight;};
    let timer=0;
    const release=()=>{observer.disconnect();clearTimeout(timer);clearTimeout(cap);pinRelease.current=null;viewport.removeEventListener('wheel',release);viewport.removeEventListener('pointerdown',release);viewport.removeEventListener('keydown',release);};
    const settle=()=>{clearTimeout(timer);timer=window.setTimeout(()=>{if(viewport.querySelector('.generating'))settle();else release();},1500);};
    const observer=new ResizeObserver(()=>{bottom();settle();});observer.observe(content);observer.observe(viewport);
    const cap=window.setTimeout(release,10000);
    viewport.addEventListener('wheel',release,{passive:true});viewport.addEventListener('pointerdown',release);viewport.addEventListener('keydown',release);
    pinRelease.current=release;bottom();settle();
  },[messages]);
  // Anchor once at a new answer's beginning. Streaming never takes over scrolling.
  useEffect(()=>{if(answerAnchor.current){const pending=scroll.current?.querySelector('[data-pending-answer=true]');if(pending){answerAnchor.current=false;pending.scrollIntoView({block:'start',behavior:'auto'});}}},[messages]);
  const [slash,setSlash]=useState('');
  async function send(text:string,attached=images,branchQuestion=editing,retry?:{command:string|null;style:typeof answerStyle},fromComposer=false){
    if(busy||submission.current||(!text.trim()&&!attached.length))return;
    // A chosen slash command travels with the question but is never typed into it.
    const responseStyle=retry?.style??answerStyle;
    // A command typed in full at the start ("/stepbystep benzene") counts the same as one picked from the menu.
    const typed=/^\/\w+/.exec(text.trim())?.[0].toLowerCase();
    const selected=retry?(retry.command?'/'+retry.command:''):fromComposer&&slash?slash:typed&&COMMAND_NAMES[typed]?typed:'';
    if(selected)text=selected+' '+text.trim().replace(/^\/\w+\s*/,'');
    if(attached.length&&config.image_support==='unsupported'){setError('This model accepts text only. Add an image reader or choose a vision-capable chat model in Model & API. Your attachments are still here.');return;}
    if(trialLeft===0||!(config.ready??config.has_key)||!config.config){openModel();return;}
    if(fromComposer&&selected)setSlash('');
    activity.current++;
    runActivity.current=activity.current;setRunCid(cidRef.current);
    draftStreamStore.clear();
    setBusy(true);setError('');setStatus('Preparing your answer…');follows.current=false;answerAnchor.current=true;
    if(replyTarget&&fromComposer)text='Replying to the earlier message "'+replyTarget.text+'":\n'+text;
    const userContentValue:UserContent={text:text.trim(),images:attached,command:selected?selected.slice(1):null};
    setReplyTarget(null);
    submission.current=userContentValue;submissionStarted.current=false;
    // A suggested follow-up is sent as-is; only clear the composer when sending its own draft.
    if(fromComposer&&attached===images){composerBox.current?.setInput('');setImages([]);setEditing(null);drafts.current.set(cid||'new',{text:'',images:[]});}
    try{
      let previous=messages;
      if(branchQuestion&&cidRef.current){const rewound=await window.bioez.request('rewindConversation',{id:cidRef.current,before_message_id:branchQuestion.id});previous=rewound.messages;}
      run.current={cid:cidRef.current,messages:[...previous,{id:'pending-user',role:'user',content:userContentValue},{id:'pending-assistant',role:'assistant',content:[],response_style:responseStyle}],receivedBlock:false,receivedDone:false};
      setMessages(run.current.messages);
      await window.bioez.chat({text:text.trim(),images:attached.map(({name,mime,data})=>({name,mime,data})),conversation_id:cidRef.current,response_style:responseStyle,level:level||'undergraduate',command:selected?selected.slice(1):null});
    }catch(e){draftStreamStore.clear();run.current=null;setRunCid(null);setError(errorMessage(e));setBusy(false);setStatus('');submission.current=null;composerBox.current?.restoreInput(text);setImages(current=>current.length?current:attached);setMessages(items=>items.filter(m=>!m.id.startsWith('pending-')));}
  }
  const sendRef=useRef(send);
  sendRef.current=send;
  async function open(id:string){const requested=++activity.current;try{const data=await window.bioez.request('getConversation',id);if(requested!==activity.current)return;const draft=drafts.current.get(id);cidRef.current=id;setCid(id);setArchived(!!conversations.find(chat=>chat.id===id)?.archived);restoreLatest.current=true;const isRun=run.current?.cid===id;draftStreamStore.setVisible(isRun);setMessages(isRun?run.current!.messages:data.messages);composerBox.current?.setInput(draft?.text||'');setImages(draft?.images||[]);setEditing(null);setError('');setChatMenu(null);setSearchOpen(false);setSearch('');follows.current=false;}catch(e){setError(errorMessage(e));}}
  async function remove(id:string){setDeleting(null);try{await window.bioez.request('deleteConversation',id);if(cid===id)newChat();await refresh();}catch(e){setError(errorMessage(e));}}
  // Answers asked from the browser extension are saved in the background; show them in the history list.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(()=>window.bioez.onHistoryChanged?.(()=>void refresh()),[]);
  function newChat(){setReplyTarget(null);activity.current++;draftStreamStore.setVisible(false);setSearch('');setArchived(false);setSearchOpen(false);setEditing(null);setChatMenu(null);const draft=drafts.current.get('new');cidRef.current=null;setCid(null);setMessages([]);setError('');composerBox.current?.setInput(draft?.text||'');setImages(draft?.images||[]);composerBox.current?.focus();}
  const pickImage=useCallback(async()=>{
    if(imagesRef.current.length>=4){setError('You can attach up to four images.');return;}
    try{const image=await window.bioez.pickImage();if(image){setImages(items=>[...items,image]);setError('');composerBox.current?.focus();}}catch(e){setError(errorMessage(e));}
  },[]);
  const intakeFiles=useCallback(async(files:File[])=>{
    if(busyRef.current)return;
    if(files.length+imagesRef.current.length>4){setError('You can attach up to four images.');return;}
    try{
      const attachments:ImageAttachment[]=[];
      for(const file of files){
        if(!['image/png','image/jpeg','image/webp'].includes(file.type))throw new Error('Use PNG, JPEG or WebP images.');
        if(file.size>MAX_IMAGE_BYTES)throw new Error('Choose an image smaller than 15 MB.');
        const dimensions=imageDimensions(await file.arrayBuffer());
        const resize=Math.min(1,MAX_IMAGE_EDGE/Math.max(dimensions.width,dimensions.height));
        const bitmap=await createImageBitmap(file,{resizeWidth:Math.max(1,Math.round(dimensions.width*resize)),resizeHeight:Math.max(1,Math.round(dimensions.height*resize)),resizeQuality:'high'});
        const scale=Math.min(1,1600/Math.max(bitmap.width,bitmap.height));
        const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));
        const context=canvas.getContext('2d');if(!context){bitmap.close();throw new Error('Image processing is unavailable.');}
        context.drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close();
        const dataUrl=canvas.toDataURL('image/png');const data=dataUrl.split(',')[1];
        if(data.length>8_000_000)throw new Error('The processed image is too large. Try a smaller image.');
        attachments.push({name:file.name||'Pasted image.png',mime:'image/png',data,dataUrl});
      }
      setImages(items=>[...items,...attachments].slice(0,4));setError('');composerBox.current?.focus();
    }catch(e){setError(errorMessage(e));}
  },[]);
  const copy=useCallback(async(message:Message)=>{try{await navigator.clipboard.writeText(answerText(message.content as Block[]));setCopied(message.id);setTimeout(()=>setCopied(''),1600);}catch{setError('Clipboard access failed. Select and copy the answer text.');}},[]);
  async function updateChat(chat:Conversation,title=chat.title,pinned=!!chat.pinned,archive=!!chat.archived){try{await window.bioez.request('updateConversation',{id:chat.id,title,pinned,archived:archive});await refresh();setChatMenu(null);setRenaming(null);return true;}catch(e){setError(errorMessage(e));return false;}}
  async function archiveChat(chat:Conversation){if(!await updateChat(chat,chat.title,!!chat.pinned,!chat.archived))return;setToast({text:chat.archived?'Chat restored':'Chat archived',undo:()=>void updateChat(chat,chat.title,!!chat.pinned,!!chat.archived)});}
  const reuse=useCallback((message:Message)=>{const content=typeof message.content==='string'?{text:message.content,images:[]}:message.content as UserContent;const parts=splitReply(content.text);setReplyTarget(parts.quote?{id:message.id,text:parts.fullQuote}:null);composerBox.current?.setInput(parts.text);setImages(content.images||[]);composerBox.current?.focus();},[]);
  const editQuestion=useCallback((message:Message)=>{reuse(message);setEditing(message);},[reuse]);
  const retryAnswer=useCallback((index:number)=>{const current=messagesRef.current;const previous=current.slice(0,index).reverse().find(message=>message.role==='user');if(previous){const content=userContent(previous);const cmd=content.command&&COMMAND_NAMES['/'+content.command]?content.command:null;const prevStyle=current[index]?.response_style;const style=prevStyle==='concise'?'concise':prevStyle?'balanced':answerStyle;void sendRef.current(content.text,content.images,previous,{command:cmd,style},false);}},[answerStyle]);
  const editPreviousQuestion=useCallback((index:number)=>{const previous=messagesRef.current.slice(0,index).reverse().find(m=>m.role==='user');if(previous)editQuestion(previous);},[editQuestion]);
  const editLastQuestion=useCallback(()=>{const previous=messagesRef.current.slice().reverse().find(message=>message.role==='user');if(previous)editQuestion(previous);},[editQuestion]);
  async function exportChat(){try{await window.bioez.saveText(messages.map(message=>`## ${message.role==='user'?'You':'BioEZ'}\n\n${message.role==='assistant'?answerText(message.content as Block[]):typeof message.content==='string'?message.content:(message.content as UserContent).text}`).join('\n\n---\n\n'));}catch(e){setError(errorMessage(e));}}
  // Switching mode or command asks the model for a fitting next question about this chat;
  // the built-in template shows until it arrives.
  const [live,setLive]=useState<{key:string;question:string}|null>(null);
  const liveCache=useRef(new Map<string,string>());
  const liveKey=cid&&last?.role==='assistant'?`${cid}|${last.id}|${answerStyle}|${slash}`:'';
  useEffect(()=>{
    if(!followupHints||busy||!liveKey||!cid||live?.key===liveKey)return;
    const supplied=!slash&&last?.role==='assistant'&&last.response_style===answerStyle?cleanSuggestion(last.follow_ups?.[0]):undefined;
    const cached=supplied||liveCache.current.get(liveKey);
    if(cached){setLive({key:liveKey,question:cached});return;}
    let current=true;
    sharedRead('suggestion:'+liveKey,()=>window.bioez.request('suggestQuestion',{id:cid,mode:answerStyle,command:slash.replace('/','')})).then(result=>{
      const question=cleanSuggestion(result.question);
      if(question){liveCache.current.set(liveKey,question);while(liveCache.current.size>64)liveCache.current.delete(liveCache.current.keys().next().value!);if(current)setLive({key:liveKey,question});}
    }).catch(()=>undefined);
    return()=>{current=false;};
  },[liveKey,busy,followupHints]);
  // True when the answer being generated belongs to the chat on screen.
  const here=busy&&(runCid!==null?runCid===cid:activity.current===runActivity.current);
  const hint=followupHints&&!busy&&last?.role==='assistant'?(live?.key===liveKey?live.question:composerSuggestion(messages,answerStyle,slash)):undefined;
  // The composer is a plain text box, so symbols are written as characters: Ca²⁺, not Ca2+ or $\ce{Ca^{2+}}$.
  const suggestion=hint&&plainMath(hint);
  const choose=useCallback((text:string)=>{composerBox.current?.setInput(text);composerBox.current?.focus();},[]);
  const replyTo=useCallback((message:Message)=>{const text=message.role==='user'?userContent(message).text:answerText(message.content as Block[]);setReplyTarget({id:message.id,text:text.slice(0,1200)});composerBox.current?.expandAndFocus();},[]);
  const handlePreview=useCallback((image:ImageAttachment)=>{setPreview(image);setZoom(100);},[]);
  const handlePublikPlan=useCallback(()=>{void window.bioez.publikPlan?.().then(r=>{if(r.choice==='own_key')setSignIn({googleReady:googleReadyRef.current,canClose:true});});},[]);
  const handleAutoReply=useCallback((box:DOMRect)=>{
    if(follows.current)return;
    let best:{id:string;text:string}|null=null;let distance=280;
    for(const message of messagesRef.current.filter(m=>m.role==='assistant')){
      const node=Array.from(scroll.current?.querySelectorAll<HTMLElement>('.message.assistant')||[]).find(el=>el.dataset.messageId===message.id);
      if(!node)continue;
      const r=node.getBoundingClientRect();
      const center=box.top+box.height/2;
      const d=Math.max(r.top-center,center-r.bottom,0);
      if(d<distance){distance=d;best={id:message.id,text:answerText(message.content as Block[]).slice(0,1200)};}
    }
    setReplyTarget(best);
  },[]);
  const handleSendFromComposer=useCallback((text:string)=>{void sendRef.current(text,imagesRef.current,editing,undefined,true);},[editing]);
  const handleClearEditing=useCallback(()=>{setEditing(null);setImages([]);},[]);
  const handleClearReply=useCallback(()=>{setReplyTarget(null);},[]);
  const handleRemoveImage=useCallback((index:number)=>{setImages(items=>items.filter((_,itemIndex)=>itemIndex!==index));},[]);
  const handleCancelGeneration=useCallback(()=>{void window.bioez.cancel();},[]);
  const handleToggleVoice=useCallback(()=>{void toggleVoice();},[whisperAvailable,voiceState,whisperBusy,whisperPhase]);
  const handleCancelWhisper=useCallback(()=>{void cancelWhisperDownload();},[]);
  const handleStartWhisper=useCallback(()=>{void startWhisperDownload();},[]);
  const handleDismissWhisper=useCallback(()=>{setWhisperBannerDismissed(true);},[]);
  const handleScrollLatest=useCallback(()=>{
    follows.current=true;
    const element=scroll.current;
    if(element){
      element.scrollTo({top:element.scrollHeight,behavior:'instant'});
    }
  },[]);

  const onFreshHome=onWeb&&showingWelcome&&cid===null&&!diagrams&&!studyOpen&&!searchOpen&&!settings&&!appearance&&!accountOpen&&!signIn&&!aboutYouOpen&&!levelOpen&&!help;

  return <>
    <div className="ambient" aria-hidden="true"/>
    <GlassEdges mode={glassMode}/>
    <UpdateCard/>
    <div className={'app-shell'+(collapsed?' sidebar-collapsed':'')}>
      <aside className="sidebar" ref={menuRef}>
        <a className="brand" href={onFreshHome?'https://researchbyayan.github.io/BioEZ/':'#'} aria-label="BioEZ home" title={onFreshHome?'Visit BioEZ website':'New Conversation'} onClick={event=>{if(onFreshHome){const main=event.currentTarget.closest('.app-shell')?.querySelector('main');if(main&&main.scrollTop>4){event.preventDefault();main.scrollTo({top:0,behavior:'smooth'});return;}return;}event.preventDefault();newChat();}}>
          <Logo mini/><Wordmark/>
        </a>
        <button className="new-chat" aria-label="New Conversation" title="New Conversation" onClick={newChat}><i className="fas fa-plus" aria-hidden="true"/><span className="new-chat-label">New Conversation</span></button>
        <button className="navigation-action" aria-label="Search all chats" title="Search messages and diagrams · ⌘/Ctrl K" onClick={()=>setSearchOpen(true)}><i className="fas fa-search" aria-hidden="true"/><span>Search Chats</span><kbd>⌘ K</kbd></button>
        <button className="navigation-action" aria-pressed={diagrams} onClick={()=>setDiagrams(true)} title="3D models and labelled drawings of the body, animals, plants, microbes and cells"><i className="fas fa-cubes" aria-hidden="true"/><span>Diagram Library</span></button>
        <button className="navigation-action" aria-pressed={studyOpen} onClick={()=>openStudy('practice')} title="Flashcards, quizzes, step-by-step help and your progress"><i className="fas fa-graduation-cap" aria-hidden="true"/><span>Study</span></button>
        <div className="sidebar-folders" aria-label="Folders" hidden={!conversations.length&&!folders.length}>
          <div className="sidebar-folders-head">
            <button type="button" className="sidebar-folders-toggle" aria-expanded={foldersOpen} onClick={()=>setFoldersOpen(v=>!v)}>
              <span>Folders</span>
              <i className={'fas '+(foldersOpen?'fa-chevron-down':'fa-chevron-right')} aria-hidden="true"/>
            </button>
            <button type="button" className="sidebar-folders-add" aria-label="New folder" title="New folder" onClick={()=>setFolderDialogOpen(true)}>
              <i className="fas fa-plus" aria-hidden="true"/>
            </button>
          </div>
          {foldersOpen&&folders.map(folder=><div key={folder} className={'sidebar-folder-row'+(activeFolder===folder?' selected':'')}>
            <button type="button" className="sidebar-folder-btn" onClick={()=>setActiveFolder(activeFolder===folder?'':folder)}>
              <i className={activeFolder===folder?'fas fa-folder-open':'far fa-folder'} aria-hidden="true"/>
              <span>{folder}</span>
            </button>
            <button type="button" className="sidebar-folder-del" aria-label={`Remove folder ${folder}`} onClick={()=>removeFolder(folder)}>×</button>
          </div>)}
        </div>
        <nav aria-label="Conversation history" className="history">
          {visibleChats.map((conversation,index)=><Fragment key={conversation.id}>{(index===0||historyGroup(visibleChats[index-1])!==historyGroup(conversation))&&<h2>{historyGroup(conversation)}</h2>}<div className={'history-item '+(cid===conversation.id?'selected':'')}>
            <button onClick={()=>void open(conversation.id)} title={conversation.title}><span>{conversation.pinned&&<i className="fas fa-thumbtack" aria-label="Pinned"/>}{busy&&conversation.id===runCid&&<span className="running-dot" role="status" aria-label="Answer in progress"/>}{conversation.title}</span></button>
            <button className="chat-menu-trigger" aria-label={`Actions for ${conversation.title}`} aria-expanded={chatMenu===conversation.id} onClick={event=>openChatMenu(conversation.id,event.currentTarget)}><i className="fas fa-ellipsis-h" aria-hidden="true"/></button>
            {chatMenu===conversation.id&&createPortal(<div ref={chatMenuRef} className="chat-menu floating" style={chatMenuPlace} role="menu" aria-label="Chat actions"><button role="menuitem" onClick={()=>{setRenaming(conversation);setRenameTitle(conversation.title);setChatMenu(null);}}><i className="fas fa-pen" aria-hidden="true"/>Rename</button><button role="menuitem" onClick={()=>void updateChat(conversation,conversation.title,!conversation.pinned)}><i className="fas fa-thumbtack" aria-hidden="true"/>{conversation.pinned?'Unpin':'Pin'}</button><button role="menuitem" disabled={busy} onClick={()=>void archiveChat(conversation)}><i className={'fas '+(conversation.archived?'fa-undo':'fa-archive')} aria-hidden="true"/>{conversation.archived?'Restore':'Archive'}</button>{folders.length>0&&<div className="chat-menu-folders" role="group" aria-label="Move to folder">{folders.map(f=><button key={f} role="menuitem" onClick={()=>assignFolder(conversation.id,chatFolders[conversation.id]===f?'':f)}><i className={chatFolders[conversation.id]===f?'fas fa-folder-open':'far fa-folder'} aria-hidden="true"/>{chatFolders[conversation.id]===f?`Remove from ${f}`:`Move to ${f}`}</button>)}</div>}<button role="menuitem" className="danger-action" aria-label={`Delete ${conversation.title}`} disabled={busy} onClick={()=>setDeleting(conversation)}><i className="fas fa-trash-alt" aria-hidden="true"/>Delete</button></div>,document.querySelector('.app-shell')||document.body)}
          </div></Fragment>)}
          {conversations.length===0&&<p className="history-empty">Your conversations will appear here.</p>}
          {conversations.length>0&&visibleChats.length===0&&<p className="history-empty">{search?'No matching chats.':archived?'No archived chats.':'No recent chats. Check Archived Chats below.'}</p>}
        </nav>
        {(archived||conversations.some(chat=>chat.archived))&&<button className="navigation-action" aria-pressed={archived} onClick={()=>{setArchived(!archived);setSearch('');setChatMenu(null);}}><i className="fas fa-archive" aria-hidden="true"/><span>{archived?'Back to Chats':'Archived Chats'}</span></button>}
        <button className="navigation-action account-entry" aria-label="Account" title="Account settings" onClick={()=>{if(accountMethod&&accountMethod!=='test')setAccountOpen(true);else setSignIn({googleReady,canClose:true});}}><i className="far fa-user-circle" aria-hidden="true"/><span>{accountProfile?.name||aboutYouName||(trialLeft!==null?'Sign In':'Account')}</span></button>
        <button className="appearance-trigger" aria-label="Settings" title="Settings" onClick={()=>setAppearance(true)}><i className="fas fa-cog" aria-hidden="true"/><span>Settings</span></button>

      {diagrams&&<Suspense fallback={null}><DiagramLibrary onClose={()=>setDiagrams(false)}/></Suspense>}</aside>
      <main>
        <header ref={topbar} className="topbar">
          <button className="sidebar-toggle" aria-label={collapsed?'Expand sidebar':'Collapse sidebar'} title={collapsed?'Expand sidebar':'Collapse sidebar'} onClick={()=>setCollapsed(!collapsed)}><i className="fas fa-columns" aria-hidden="true"/></button>
          <span className="conversation-title">{conversations.find(conversation=>conversation.id===cid)?.title||'New Conversation'}</span>
          <button className="mobile-search icon-action" aria-label="Find a chat" onClick={()=>setSearchOpen(true)}><i className="fas fa-search" aria-hidden="true"/></button>
          {cid&&messages.length>0&&<button className="export-chat study-from-chat" aria-label="Generate flashcards or quiz from this chat" title="Generate flashcards or quiz from this chat" disabled={busy} onClick={()=>openStudy('practice',{mode:'generate',topic:''})}><i className="fas fa-layer-group" aria-hidden="true"/><span>Study This Chat</span></button>}
          {messages.length>0&&<button className="export-chat" aria-label="Export conversation" title="Export conversation as Markdown" disabled={busy} onClick={()=>void exportChat()}><i className="fas fa-file-export" aria-hidden="true"/></button>}
          <button className="settings-trigger" aria-label="Model settings" title={config.config?`${config.config.model} · Manage model and API`:'Connect your API'} disabled={busy} onClick={openModel}>
            <span>{config.config?.model.split('/').pop()||'Choose a model'}</span>
            <i className="fas fa-chevron-down" aria-hidden="true"/>
          </button>
          <BugButton/>
          {window.bioez?.platform!=='darwin'&&window.bioez?.platform!=='web'&&<div className="window-controls" aria-label="Window controls">
            <button aria-label="Minimize window" title="Minimize" onClick={()=>void window.bioez.windowAction('minimize')}><i className="fas fa-minus" aria-hidden="true"/></button>
            <button aria-label="Maximize or restore window" title="Maximize or restore" onClick={()=>void window.bioez.windowAction(nativeFullscreen?'toggle-fullscreen':'toggle-maximize')}><i className="far fa-square" aria-hidden="true"/></button>
            <button className="window-close" aria-label="Close window" title="Close" onClick={()=>void window.bioez.windowAction('close')}><i className="fas fa-times" aria-hidden="true"/></button>
          </div>}
        </header>
        <DesktopPromo show={onWeb&&!signIn&&!aboutYouOpen&&!settings&&!appearance&&!accountOpen&&!levelOpen}/>
        <div ref={scroll} className="conversation-scroll">
          {showingWelcome?<section className="welcome">
            <div className="hero-mark"><Logo/></div>
            <h1 aria-label="Biology, clearer.">Biology, <HeroWord/></h1>
            <p>Ask a question, explore a diagram or test what you know.</p>
          </section>:<MessageList
            messages={messages}
            busy={busy}
            copied={copied}
            status={status}
            hasPublikPlan={!!window.bioez?.publikPlan}
            endRef={end}
            onEdit={editQuestion}
            onPreview={handlePreview}
            onChoice={choose}
            onReply={replyTo}
            onCopy={copy}
            onRetry={retryAnswer}
            onEditPrevious={editPreviousQuestion}
            onOpenModel={openModel}
            onPublikPlan={handlePublikPlan}
          />}
        </div>
        {messages.length>0&&<ChatScrollbar target={scroll} onLatest={handleScrollLatest}/>}
        <ComposerBox
          ref={composerBox}
          cid={cid}
          showingWelcome={showingWelcome}
          hasMessages={messages.length>0}
          composerDocked={composerDocked}
          replyTarget={replyTarget}
          editing={editing}
          images={images}
          imageSupport={config.image_support}
          configModel={config.config?.model}
          trialLeft={trialLeft}
          busy={busy}
          here={here}
          slash={slash}
          answerStyle={answerStyle}
          suggestion={suggestion}
          error={error}
          whisperAvailable={whisperAvailable}
          whisperPhase={whisperPhase}
          whisperBusy={whisperBusy}
          whisperPercent={whisperState?.percent}
          whisperMessage={whisperState?.message}
          whisperBannerDismissed={whisperBannerDismissed}
          voiceState={voiceState}
          onDraftTextChange={handleDraftTextChange}
          onSlashChange={setSlash}
          onAnswerStyleChange={setAnswerStyle}
          onClearEditing={handleClearEditing}
          onClearReply={handleClearReply}
          onAutoReply={handleAutoReply}
          onEditLastQuestion={editLastQuestion}
          onRemoveImage={handleRemoveImage}
          onPickImage={pickImage}
          onIntakeFiles={intakeFiles}
          onOpenModel={openModel}
          onSend={handleSendFromComposer}
          onCancel={handleCancelGeneration}
          onToggleVoice={handleToggleVoice}
          onCancelWhisper={handleCancelWhisper}
          onStartWhisper={handleStartWhisper}
          onDismissWhisper={handleDismissWhisper}
        />
        {showingWelcome&&<Suspense fallback={null}><HomeStart connected={!!(config.ready??config.has_key)} onConnect={openModel} onDiagrams={()=>setDiagrams(true)} onStudy={tab=>openStudy(tab)}/></Suspense>}
      </main>
      {studyOpen&&<Dialog title="Study" className="study-window" onClose={()=>setStudyOpen(false)}>
        <div className="connection-tabs study-window-tabs" role="tablist" aria-label="Study sections">
          {([['practice','Practice','fa-layer-group'],['guide','Guide Me','fa-compass'],['progress','Progress','fa-chart-line']] as const).map(([id,label,icon])=>
            <button key={id} type="button" role="tab" aria-selected={studyTab===id||(id==='practice'&&studyTab==='diagrams')} onClick={()=>{setStudyTopic('');setStudyTab(id);if(id==='practice')setStudyPracticeMode('review');}}>
              <i className={'fas '+icon} aria-hidden="true"/>
              <span>{label}</span>
            </button>)}
        </div>
        {(studyTab==='practice'||studyTab==='diagrams')&&<div className="organism-tabs practice-tabs" role="tablist" aria-label="Practice sections">
          {([['flashcards','Flashcards'],['quizzes','Quizzes'],['diagrams','Diagram Quiz']] as const).map(([id,label])=>
            <button key={id} type="button" role="tab" aria-selected={id==='diagrams'?studyTab==='diagrams':studyTab==='practice'&&studySection===id} onClick={()=>{setStudyTopic('');if(id==='diagrams'){setStudyTab('diagrams');setStudyLaunchKey(k=>k+1);}else{setStudyTab('practice');setStudySection(id);if(studyTab!=='practice')setStudyPracticeMode('review');}}}>{label}</button>)}
        </div>}
        <div className="study-window-body" role="tabpanel">
          <RenderBoundary key={`${studyTab}-${studyLaunchKey}`}>
            <Suspense fallback={<p className="muted" role="status">Loading Study…</p>}>
              {studyTab==='practice'&&<ReviewScreen
                key={`practice-${studyLaunchKey}`}
                request={studyRequest}
                activeConversationId={cid}
                activeConversationTitle={conversations.find(c=>c.id===cid)?.title||''}
                conversations={conversations.filter(c=>!c.archived).map(c=>({id:c.id,title:c.title}))}
                initialTopic={studyTopic}
                mode={studyPracticeMode}
                onMode={setStudyPracticeMode}
                section={studySection}
                onSection={setStudySection}
                level={level||'undergraduate'}
                onResultsChanged={bumpStudyRevision}
              />}
              {studyTab==='guide'&&<GuideMePanel
                key={`guide-${studyLaunchKey}`}
                request={studyRequest}
                level={level||'undergraduate'}
                conversationId={cid}
                initialQuestion={studyTopic}
              />}
              {studyTab==='diagrams'&&<DiagramQuiz
                key={`diagrams-${studyLaunchKey}`}
                initialTopic={studyTopic}
                request={studyRequest}
                onComplete={bumpStudyRevision}
              />}
              {studyTab==='progress'&&<ProgressPage
                revision={studyRevision}
                onPracticeTopic={(topic,source)=>{
                  if(source==='diagram_quiz'){
                    openStudy('diagrams',{topic});
                  }else{
                    openStudy('practice',{topic,mode:source==='flashcard'?'review':'generate',section:source==='flashcard'?'flashcards':'quizzes'});
                  }
                }}
              />}
            </Suspense>
          </RenderBoundary>
        </div>
      </Dialog>}
      {appearance&&<Dialog title="Settings" className="settings-window" onClose={()=>setAppearance(false)}><div className="settings-layout">
        <nav className="settings-tabs" aria-label="Settings sections">{([['general','General','fa-graduation-cap'],['appearance','Appearance','fa-adjust'],['model','Model & API','fa-key'],['about','About','fa-info-circle']] as const).map(([id,label,icon])=><button type="button" key={id} aria-current={settingsTab===id?'page':undefined} onClick={()=>{if(id==='model'){setAppearance(false);openModel();}else setSettingsTab(id);}}><i className={'fas '+icon} aria-hidden="true"/>{label}</button>)}</nav>
        <div className="settings-pane">
          {settingsTab==='general'&&<section aria-label="General"><div className="setting-row"><div><b>Biology Level</b><small>Sets vocabulary and depth of every answer.</small></div><button type="button" className="setting-value" onClick={()=>setLevelOpen(true)}>{LEVELS[level||'undergraduate'].short}<i className="fas fa-chevron-right" aria-hidden="true"/></button></div><div className="setting-row shortcuts-row"><div><b>Keyboard Shortcuts</b><small>See every shortcut.</small></div><button type="button" className="setting-value" onClick={()=>{setAppearance(false);setHelp(true);}}>View Shortcuts<i className="fas fa-chevron-right" aria-hidden="true"/></button></div><div className="setting-row"><div><b id="followup-hints-label">Follow Up</b><small>Suggests a next question in the message box. Press Tab or double-tap the box to use it.</small></div><button type="button" role="switch" aria-checked={followupHints} aria-labelledby="followup-hints-label" className="toggle-switch" onClick={()=>{const next=!followupHints;setFollowupHints(next);localStorage.setItem('bioez-followup-hints',next?'on':'off');}}><span className="toggle-knob"/><span className="toggle-text">{followupHints?'On':'Off'}</span></button></div><div className="setting-row"><div><b>Report a Bug</b><small>Share feedback or report a problem with BioEZ.</small></div><button type="button" className="setting-value" onClick={()=>{setAppearance(false);window.setTimeout(openBugReport,0);}}>Report a Bug<i className="fas fa-chevron-right" aria-hidden="true"/></button></div></section>}
          {settingsTab==='appearance'&&<section aria-label="Appearance"><div className="setting-row"><div><b id="composer-dock-label">Keep Message Box at Bottom</b><small>Turn off to float it over answers, so you can reply near an earlier question.</small></div><button type="button" role="switch" aria-checked={composerDocked} aria-labelledby="composer-dock-label" className="toggle-switch" onClick={()=>setComposerDocked(value=>!value)}><span className="toggle-knob"/><span className="toggle-text">{composerDocked?'On':'Off'}</span></button></div>{!onWeb&&<div className="setting-row"><div><b id="native-fullscreen-label">Windowed Maximize</b><small>Fills the screen but keeps your menu bar and Dock or taskbar. Turn off for full screen.</small></div><button type="button" role="switch" aria-checked={!nativeFullscreen} aria-labelledby="native-fullscreen-label" className="toggle-switch" onClick={()=>{const next=!nativeFullscreen;setNativeFullscreen(next);localStorage.setItem('bioez-native-fullscreen',next?'on':'off');}}><span className="toggle-knob"/><span className="toggle-text">{nativeFullscreen?'Off':'On'}</span></button></div>}<div className="setting-row"><div><b id="glass-effects-label">Glass Effects</b><small>Glass edges and highlights on cards and panels.</small></div><button type="button" role="switch" aria-checked={glassMode==='on'} aria-labelledby="glass-effects-label" className="toggle-switch" onClick={()=>setGlassMode(glassMode==='on'?'off':'on')}><span className="toggle-knob"/><span className="toggle-text">{glassMode==='on'?'On':'Off'}</span></button></div>{!onWeb&&<div className="setting-row stacked"><label htmlFor="glass"><b>Background Opacity</b><span>{glass}%</span></label><input id="glass" type="range" min="50" max="100" value={glass} onChange={event=>setGlass(Number(event.target.value))}/><small>{reducedTransparency?'Desktop blur is turned off in your system settings.':'Desktop blur uses your system’s transparency settings.'}</small></div>}</section>}
          {settingsTab==='about'&&<Suspense fallback={<p role="status">Loading About…</p>}><About onReportBug={()=>{setAppearance(false);window.setTimeout(openBugReport,0);}}/></Suspense>}
        </div>
      </div></Dialog>}
      {settings&&<Suspense fallback={null}><Settings publikOnly={accountMethod==='publik'} level={level||'undergraduate'} onLevel={chooseLevel} initial={config} onClose={()=>setSettings(false)} onSave={setConfig}/></Suspense>}
      {folderDialogOpen&&<Dialog title="New Folder" onClose={()=>{setFolderDialogOpen(false);setNewFolderName('');}}><form className="rename-form" onSubmit={event=>{event.preventDefault();addFolder(newFolderName);}}><input autoFocus aria-label="Folder name" maxLength={32} placeholder="e.g. Cell Biology, Genetics, Exam Prep" value={newFolderName} onChange={event=>setNewFolderName(event.target.value)}/><div><button type="button" onClick={()=>{setFolderDialogOpen(false);setNewFolderName('');}}>Cancel</button><button type="submit" disabled={!newFolderName.trim()}>Create</button></div></form></Dialog>}
      {renaming&&<Dialog title="Rename Conversation" onClose={()=>setRenaming(null)}><form className="rename-form" onSubmit={event=>{event.preventDefault();void updateChat(renaming,renameTitle.trim());}}><input autoFocus aria-label="Conversation name" maxLength={80} value={renameTitle} onChange={event=>setRenameTitle(event.target.value)}/><div><button type="button" onClick={()=>setRenaming(null)}>Cancel</button><button type="submit" disabled={!renameTitle.trim()}>Save</button></div></form></Dialog>}
      {deleting&&<Dialog title="Delete chat?" className="confirm-dialog" onClose={()=>setDeleting(null)}><p className="confirm-text">“{deleting.title}” and its saved diagrams will be {onWeb?'permanently removed':'removed from this Mac'}. This can’t be undone.</p><div className="confirm-actions"><button type="button" autoFocus onClick={()=>setDeleting(null)}>Cancel</button><button type="button" className="danger" onClick={()=>void remove(deleting.id)}>Delete</button></div></Dialog>}
      {searchOpen&&<Dialog title="Search Chats" className="search-dialog" onClose={()=>{setSearchOpen(false);setSearch('');}}><label className="search-field"><i className="fas fa-search" aria-hidden="true"/><input autoFocus data-autofocus aria-label="Search messages and diagrams" maxLength={200} placeholder="Find a topic, diagram or answer…" value={search} onChange={event=>setSearch(event.target.value)}/></label><p className="muted">Searches every message, including archived chats.</p><div className="search-results" aria-busy={searching}>{searchError?<p role="alert">{searchError}</p>:searching?<p role="status">Searching…</p>:search.trim()&&results.length===0?<p>No matching messages.</p>:(search.trim()?results:conversations.slice(0,12)).map(chat=><button key={chat.id} disabled={busy} onClick={()=>void open(chat.id)}><i className={'fas '+(chat.archived?'fa-archive':'fa-comment-alt')} aria-hidden="true"/><span><strong>{chat.title}</strong><small>{chat.snippet||new Date(chat.updated).toLocaleDateString()}</small></span>{chat.archived&&<em>Archived</em>}</button>)}</div></Dialog>}
      {accountOpen&&!signIn&&!aboutYouOpen&&<AccountDialog method={accountMethod} name={aboutYouName} email={accountEmail} profile={accountProfile} level={level||'undergraduate'} onEditProfile={()=>{setAccountOpen(false);setAboutYouDismissible(true);setAboutYouOpen(true);}} onSwitchMethod={()=>{setAccountOpen(false);setSignIn({googleReady,canClose:true});}} onOpenLegal={kind=>setLegalOpen(kind)} onSignOut={()=>{void window.bioez.signOut?.().then(signedOut).catch(e=>setError(errorMessage(e)));}} onClose={()=>setAccountOpen(false)}/>}
      {signIn&&<SignIn googleReady={signIn.googleReady} publikReady={publikReady} onDone={signedIn} onOpenLegal={kind=>setLegalOpen(kind)} initialError={signIn.error} onClose={signIn.canClose?()=>setSignIn(null):undefined} onSignOut={signIn.canClose&&accountMethod?()=>{void window.bioez.signOut?.().then(signedOut);}:undefined}/>}
      {aboutYouOpen&&!signIn&&<AboutYou initialName={aboutYouName} initialLevel={level||'undergraduate'} initialProfile={aboutYouDismissible?accountProfile:null} onDone={aboutYouDone} onClose={aboutYouDismissible?()=>setAboutYouOpen(false):undefined}/>}
      {accountProfile&&accountProfile.consent_version!==LEGAL_VERSION&&!signIn&&!aboutYouOpen&&!accountOpen&&<Dialog title="We updated our Terms & Privacy Policy" onClose={()=>{}} dismissible={false} className="legal-dialog">
        <p className="level-intro">Please review and accept version {LEGAL_VERSION} to keep using BioEZ.</p>
        <div className="account-actions">
          <button type="button" className="account-action-btn" onClick={()=>setLegalOpen('terms')}><i className="fas fa-file-contract account-action-icon" aria-hidden="true"/><span>Read Terms of Use</span><i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/></button>
          <button type="button" className="account-action-btn" onClick={()=>setLegalOpen('privacy')}><i className="fas fa-shield-alt account-action-icon" aria-hidden="true"/><span>Read Privacy Policy</span><i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/></button>
        </div>
        <div className="account-actions account-actions-footer">
          <button type="button" className="sign-in-pill-primary" onClick={()=>{const updated={...accountProfile,consent_version:LEGAL_VERSION,consent_at:new Date().toISOString()};setAccountProfile(updated);void window.bioez.saveProfile?.(updated);}}>Accept and Continue</button>
          <button type="button" className="account-action-btn" onClick={()=>{void window.bioez.signOut?.().then(signedOut);}}>Log Out</button>
        </div>
      </Dialog>}
      {legalOpen&&<LegalModal kind={legalOpen} onClose={()=>setLegalOpen(null)}/>}
      {levelOpen&&!signIn&&!aboutYouOpen&&<LevelChooser current={level} onChoose={chooseLevel} onClose={()=>{if(!level)chooseLevel('undergraduate');else setLevelOpen(false);}}/>}
      {help&&<Dialog title="Keyboard Shortcuts" onClose={()=>setHelp(false)}><dl className="shortcut-list">{[['Search All Chats','⌘ / Ctrl + K'],['New Conversation','⌘ / Ctrl + Shift + O'],['Keyboard Shortcuts','⌘ / Ctrl + /'],['Send Question','Enter'],['New Line','Shift + Enter'],['Edit Last Question','↑ in an empty composer'],['Close a Dialog or Menu','Esc']].map(([action,key])=><div key={action}><dt>{action}</dt><dd><kbd>{key}</kbd></dd></div>)}</dl><p className="muted">Paste or drop PNG, JPEG and WebP images into the composer.</p></Dialog>}
      {preview&&<Dialog title="Image Preview" className="image-dialog" onClose={()=>setPreview(null)}><div className="image-viewer"><img style={{width:`${zoom}%`}} src={preview.dataUrl||`data:${preview.mime};base64,${preview.data}`} alt="Attached image"/></div><label className="zoom-control">Zoom <input type="range" aria-label="Image zoom" min="50" max="200" step="10" value={zoom} onChange={event=>setZoom(Number(event.target.value))}/><span>{zoom}%</span></label></Dialog>}
      {onWeb&&serverWaking&&<div className="toast server-waking" role="status"><i className="fas fa-circle-notch fa-spin" aria-hidden="true"/><span>Waking up the server…</span></div>}
      {toast&&<div className="toast" role="status"><span>{toast.text}</span>{toast.undo&&<button onClick={()=>{toast.undo?.();setToast(null);}}>Undo</button>}<button aria-label="Dismiss notification" onClick={()=>setToast(null)}><i className="fas fa-times" aria-hidden="true"/></button></div>}
    </div>
  </>;
}
