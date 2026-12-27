// What the model list says a model can do, in words. The facts come from the public models.dev
// catalogue by way of the engine; a model the catalogue has never heard of simply has none, and
// the screen looks exactly as it did before.
export type ModelFacts={images?:boolean;reasoning?:boolean;tools?:boolean;context?:number|null};

// Round numbers a person can hold in their head, not exact token counts nobody checks.
export function contextSize(tokens?:number|null){
  if(typeof tokens!=='number'||!Number.isFinite(tokens)||tokens<=0)return '';
  if(tokens>=1000000)return `${Math.round(tokens/100000)/10}M context`;
  return `${Math.round(tokens/1000)}K context`;
}

export function modelFacts(model?:ModelFacts|null){
  if(!model)return [];
  // "images" is the only one worth stating in the negative: picking a model that cannot read them
  // is a mistake somebody makes once per upload, and the list is where they can still avoid it.
  const facts=[model.images===true?'Reads images':model.images===false?'Text only':'',
    model.reasoning?'Thinks before answering':'',
    model.tools?'Uses tools':'',
    contextSize(model.context)];
  return facts.filter(Boolean);
}

// The vision slot reads what is on the page: a model with no image input cannot do that job at all,
// and saying so here is kinder than an upload that fails later with a provider's own error text.
export function visionWarning(model:ModelFacts|null|undefined,vision:boolean){
  return vision&&model?.images===false?'This model cannot read images, so picture questions will fail. Choose a model that reads images.':'';
}
