import {DiagramThumb} from './DiagramThumb';
import {DIAGRAMS} from './diagramCatalog';
import explore from './home/explore.webp';
import exploreStill from './home/explore-still.webp';
import quiz from './home/quiz.webp';
import quizStill from './home/quiz-still.webp';

/** A recording of a real 3D model turning (scripts/build-home-previews.mjs); still when the system asks for less motion.
 *  The second image takes over while a window covers the home screen (see chat-layout.css). */
const Clip=({moving,still}:{moving:string;still:string})=><><picture><source media="(prefers-reduced-motion: reduce)" srcSet={still}/><img src={moving} alt="" draggable={false}/></picture><img className="home-still" src={still} alt="" draggable={false}/></>;
const PICTURES={
  explore:<Clip moving={explore} still={exploreStill}/>,
  quiz:<><Clip moving={quiz} still={quizStill}/><i className="home-target"/></>,
  practice:<span className="home-flip"><span className="home-face"><DiagramThumb entry={{id:'virus-bacteriophage',kind:'section'}}/><em>What is this?</em></span><span className="home-face is-back"><strong>Bacteriophage</strong><em>A virus that infects bacteria</em></span></span>,
  guide:<span className="home-steps">{[['fa-sun','Light'],['fa-leaf','Leaf'],['fa-cube','Sugar']].map(([icon,label])=><span key={label}><i className={'fas '+icon}/><em>{label}</em></span>)}</span>,
};

/** What BioEZ can do, one click away on the empty home screen. */
export default function HomeStart({connected,onConnect,onDiagrams,onStudy}:{connected:boolean;onConnect:()=>void;onDiagrams:()=>void;onStudy:(tab:'practice'|'guide'|'diagrams')=>void}){
  const count=DIAGRAMS.filter(d=>!d.hidden).length;
  const cards=[
    {id:'explore',title:'Explore Diagrams',about:`${count} interactive models and drawings`,open:onDiagrams},
    {id:'quiz',title:'Diagram Quiz',about:'Find each part on the picture',open:()=>onStudy('diagrams')},
    {id:'practice',title:'Practice',about:'Flashcards and quizzes from any topic',open:()=>onStudy('practice')},
    {id:'guide',title:'Guide Me',about:'Work through a problem step by step',open:()=>onStudy('guide')},
  ] as const;
  return <section className="home-start" aria-label="Get Started">
    {!connected&&<p className="home-connect"><i className="fas fa-plug" aria-hidden="true"/><span>Connect an AI service to ask questions. Diagrams and diagram quizzes work without one.</span><button type="button" onClick={onConnect}>Connect a Service</button></p>}
    <div className="home-cards">{cards.map(c=><button type="button" key={c.id} onClick={c.open}><span className="home-picture" aria-hidden="true">{PICTURES[c.id]}</span><b>{c.title}</b><small>{c.about}</small></button>)}</div>
  </section>;
}
