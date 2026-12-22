// The Expand slider: first the systems (or parts) move apart, then every piece is laid out flat without overlaps.
// The idea comes from Human Atlas (github.com/ashemag/human-atlas, MIT); this is BioEZ's own implementation.
import type * as THREE_NS from 'three';

type Three=typeof THREE_NS;
type Mesh=THREE_NS.Mesh;
type Vector3=THREE_NS.Vector3;

export interface Cell {x:number;y:number}
export interface Size {width:number;height:number}

/**
 * Packs boxes into rows, tallest first. Shorter boxes stack under each other inside a row, so one very tall piece
 * (the skin) does not leave a band of empty space beside it. Cells are centres, around a layout centred on zero.
 */
export function packPieces(sizes:Size[],gap:number,aspect:number):{cells:Cell[];width:number;height:number}{
  if(!sizes.length)return {cells:[],width:0,height:0};
  const order=sizes.map((s,i)=>({i,w:s.width+gap,h:s.height+gap})).sort((a,b)=>b.h-a.h||b.w-a.w||a.i-b.i);
  const area=order.reduce((sum,b)=>sum+b.w*b.h,0),widest=Math.max(...order.map(b=>b.w));
  const limit=Math.max(widest,Math.sqrt(area*Math.max(.4,Math.min(2.5,aspect)))*1.08);
  const rows:{y:number;h:number;used:number;columns:{x:number;w:number;used:number}[]}[]=[];
  const cells:Cell[]=new Array(sizes.length);
  let bottom=0,width=0;
  for(const box of order){
    let place:{x:number;y:number}|null=null;
    for(const row of rows){
      const column=row.columns.find(c=>box.w<=c.w&&c.used+box.h<=row.h);
      if(column){place={x:column.x,y:row.y+column.used};column.used+=box.h;break;}
      if(row.used+box.w<=limit){place={x:row.used,y:row.y};row.columns.push({x:row.used,w:box.w,used:box.h});row.used+=box.w;width=Math.max(width,row.used);break;}
    }
    if(!place){
      place={x:0,y:bottom};rows.push({y:bottom,h:box.h,used:box.w,columns:[{x:0,w:box.w,used:box.h}]});
      bottom+=box.h;width=Math.max(width,box.w);
    }
    cells[box.i]={x:place.x+box.w/2,y:-(place.y+box.h/2)};
  }
  return {cells:cells.map(c=>({x:c.x-width/2,y:c.y+bottom/2})),width,height:bottom};
}

/** Triangle indices left and right of the body's midline, or null when the piece crosses it or sits on one side. */
export function splitSides(index:ArrayLike<number>,x:(vertex:number)=>number):[number[],number[]]|null{
  const left:number[]=[],right:number[]=[];
  for(let i=0;i+2<index.length;i+=3){
    const a=index[i],b=index[i+1],c=index[i+2],xa=x(a),xb=x(b),xc=x(c);
    if(xa<0&&xb<0&&xc<0)left.push(a,b,c);
    else if(xa>0&&xb>0&&xc>0)right.push(a,b,c);
    else return null;
  }
  return left.length&&right.length?[left,right]:null;
}

interface Piece {key:string;system:string;meshes:{mesh:Mesh;base:Vector3;toLocal:THREE_NS.Matrix3}[];centre:Vector3;size:Vector3;now:Vector3;goal:Vector3}

export function createExploder(T:Three,{unit,sided,onMesh}:{unit:number;sided:boolean;onMesh:(key:string,mesh:Mesh,from:Mesh)=>void}){
  const pieces:Piece[]=[];
  let amount=0,aspect=1,hidden:ReadonlySet<string>=new Set(),flat={width:0,height:0};
  const smooth=(t:number)=>t*t*(3-2*t);

  const addPiece=(key:string,system:string,meshes:Mesh[],start?:Vector3)=>{
    const box=new T.Box3();
    meshes.forEach(m=>{m.updateWorldMatrix(true,false);if(!m.geometry.boundingBox)m.geometry.computeBoundingBox();box.union(m.geometry.boundingBox!.clone().applyMatrix4(m.matrixWorld));});
    pieces.push({key,system,centre:box.getCenter(new T.Vector3()),size:box.getSize(new T.Vector3()),now:start?.clone()??new T.Vector3(),goal:new T.Vector3(),
      meshes:meshes.map(mesh=>({mesh,base:mesh.position.clone(),toLocal:new T.Matrix3().setFromMatrix4(mesh.parent!.matrixWorld.clone().invert())}))});
  };

  /** Pairs modelled as one piece (both biceps, both kidneys) come apart into a left and a right piece. */
  const halves=(key:string,mesh:Mesh):[Mesh,Mesh]|null=>{
    const {geometry}=mesh,position=geometry.getAttribute('position'),index=geometry.getIndex();
    if(!index)return null;
    const sides=splitSides(index.array,v=>position.getX(v));
    if(!sides)return null;
    const [a,b]=sides.map(side=>{
      const half=new T.BufferGeometry();
      for(const [name,attribute] of Object.entries(geometry.attributes))half.setAttribute(name,attribute);
      half.setIndex(side);
      const box=new T.Box3(),point=new T.Vector3();
      side.forEach(v=>box.expandByPoint(point.fromBufferAttribute(position as THREE_NS.BufferAttribute,v)));
      half.boundingBox=box;half.boundingSphere=box.getBoundingSphere(new T.Sphere());
      return half;
    });
    const second=new T.Mesh(b,mesh.material);
    second.name=mesh.name;second.position.copy(mesh.position);second.quaternion.copy(mesh.quaternion);second.scale.copy(mesh.scale);second.visible=mesh.visible;
    mesh.parent!.add(second);
    mesh.geometry=a;mesh.children.forEach(child=>{if((child as Mesh).isMesh)(child as Mesh).geometry=a;});
    onMesh(key,second,mesh);
    return [mesh,second];
  };

  const add=(key:string,system:string,meshes:Mesh[],start?:Vector3)=>{
    const pair=sided&&meshes.length===1?halves(key,meshes[0]):null;
    if(pair)pair.forEach(m=>addPiece(key,system,[m],start));else addPiece(key,system,meshes,start);
  };

  const plan=()=>{
    const visible=pieces.filter(p=>!hidden.has(p.key));
    const layout=packPieces(visible.map(p=>({width:p.size.x,height:p.size.y})),unit*.012,aspect);
    flat={width:layout.width,height:layout.height};
    const systems=[...new Set(pieces.map(p=>p.system))];
    const apart=smooth(Math.min(1,amount/.5)),spread=smooth(Math.max(0,(amount-.5)/.5));
    const cells=new Map(visible.map((p,i)=>[p,layout.cells[i]]));
    pieces.forEach(p=>{
      const first=new T.Vector3();
      if(systems.length>1){
        const angle=systems.indexOf(p.system)/systems.length*Math.PI*2;
        first.set(Math.sin(angle)*unit*.36,p.centre.y*.12,Math.cos(angle)*unit*.36);
      }else first.copy(p.centre).multiplyScalar(.9);
      first.multiplyScalar(apart);
      const cell=cells.get(p);
      p.goal.copy(first);
      if(cell&&spread)p.goal.lerp(new T.Vector3(cell.x,cell.y,0).sub(p.centre),spread);
    });
  };

  return {
    add,
    has:(key:string)=>pieces.some(p=>p.key===key),
    /** Removes a piece that more detailed ones replace; returns where it was, so they start from there. */
    remove(key:string){const at=pieces.find(p=>p.key===key)?.now.clone();for(let i=pieces.length-1;i>=0;i--)if(pieces[i].key===key)pieces.splice(i,1);return at;},
    set(next:{amount?:number;aspect?:number;hidden?:ReadonlySet<string>}){amount=next.amount??amount;aspect=next.aspect??aspect;hidden=next.hidden??hidden;plan();},
    get amount(){return amount;},
    get flat(){return flat;},
    get count(){return pieces.length;},
    /** Box around the visible pieces once they arrive, for framing. */
    bounds(){const box=new T.Box3(),half=new T.Vector3(),at=new T.Vector3();
      pieces.forEach(p=>{if(hidden.has(p.key))return;half.copy(p.size).multiplyScalar(.5);at.copy(p.centre).add(p.goal);box.expandByPoint(at.clone().sub(half));box.expandByPoint(at.clone().add(half));});return box;},
    /** Moves every piece towards its place; returns false once they have all arrived. */
    step(share:number){
      let moving=false;const local=new T.Vector3();
      for(const p of pieces){
        if(p.now.distanceToSquared(p.goal)<unit*unit*1e-9){if(p.now.equals(p.goal))continue;p.now.copy(p.goal);}
        else {p.now.lerp(p.goal,share);moving=true;}
        for(const {mesh,base,toLocal} of p.meshes)mesh.position.copy(local.copy(p.now).applyMatrix3(toLocal).add(base));
      }
      return moving;
    },
    /** The piece whose space on the flat layout holds this point: small pieces are easy to point at. */
    at(x:number,y:number){
      return pieces.find(p=>!hidden.has(p.key)&&Math.abs(p.centre.x+p.now.x-x)<=p.size.x/2+unit*.006&&Math.abs(p.centre.y+p.now.y-y)<=p.size.y/2+unit*.006)?.key??null;
    },
  };
}
