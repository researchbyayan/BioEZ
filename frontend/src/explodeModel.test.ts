import {expect,it} from 'vitest';
import * as THREE from 'three';
import {createExploder,packPieces,splitSides} from './explodeModel';

const sizes=[{width:60,height:170},...Array.from({length:380},(_,i)=>({width:1+(i*7)%23,height:1+(i*13)%41}))];

it.each([.6,1,2])('lays every piece out without overlaps (aspect %s)',aspect=>{
  const {cells,width,height}=packPieces(sizes,1,aspect);
  const boxes=cells.map((c,i)=>({l:c.x-sizes[i].width/2,r:c.x+sizes[i].width/2,b:c.y-sizes[i].height/2,t:c.y+sizes[i].height/2}));
  for(let i=0;i<boxes.length;i++){
    expect(boxes[i].l).toBeGreaterThanOrEqual(-width/2);expect(boxes[i].r).toBeLessThanOrEqual(width/2);
    expect(boxes[i].b).toBeGreaterThanOrEqual(-height/2);expect(boxes[i].t).toBeLessThanOrEqual(height/2);
    for(let j=0;j<i;j++)expect(boxes[i].l<boxes[j].r&&boxes[j].l<boxes[i].r&&boxes[i].b<boxes[j].t&&boxes[j].b<boxes[i].t).toBe(false);
  }
},15000);

it('splits a pair at the midline but never cuts through a piece',()=>{
  const x=[-3,-2,-1,1,2,3];
  expect(splitSides([0,1,2,3,4,5],v=>x[v])).toEqual([[0,1,2],[3,4,5]]);
  expect(splitSides([0,1,3],v=>x[v])).toBeNull();
  expect(splitSides([0,1,2],v=>x[v])).toBeNull();
});

it('expands, repacks without hidden pieces and returns exactly to the start',()=>{
  const root=new THREE.Group(),exploder=createExploder(THREE,{unit:10,sided:false,onMesh:()=>{}});
  const meshes=[-3,0,3].map((x,i)=>{const m=new THREE.Mesh(new THREE.BoxGeometry(1,1,1));m.position.set(x,i,0);m.rotation.x=.5;root.add(m);return m;});
  root.rotation.x=-Math.PI/2;root.updateMatrixWorld(true);
  const before=meshes.map(m=>m.position.clone());
  meshes.forEach((m,i)=>exploder.add('p'+i,'',[m]));
  exploder.set({amount:1});exploder.step(1);root.updateMatrixWorld(true);
  meshes.forEach(m=>expect(m.getWorldPosition(new THREE.Vector3()).z).toBeCloseTo(0));
  const wide=exploder.flat.width*exploder.flat.height;
  exploder.set({hidden:new Set(['p1'])});
  expect(exploder.flat.width*exploder.flat.height).toBeLessThan(wide);
  exploder.set({amount:0,hidden:new Set()});exploder.step(1);
  meshes.forEach((m,i)=>expect(m.position.distanceTo(before[i])).toBeLessThan(1e-9));
});
