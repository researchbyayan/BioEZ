// Slash commands shown as named tags; the slash itself is never displayed.
export const COMMAND_NAMES:Record<string,string>={'/versus':'Versus','/stepbystep':'Step by step','/practice':'Practice','/calc':'Calc'};

export interface CommandQuery {start:number;end:number;query:string}
export function commandQuery(value:string,caret:number):CommandQuery|undefined{
 const left=value.slice(0,caret),match=/(?:^|[\s(])\/([a-z]*)$/i.exec(left);
 if(!match)return;
 const start=caret-match[1].length-1;
 const tail=/^[a-z]*/i.exec(value.slice(caret))![0];
 return {start,end:caret+tail.length,query:match[1].toLowerCase()};
}
export function removeCommandQuery(value:string,range:CommandQuery){
 const before=value.slice(0,range.start),after=value.slice(range.end);
 return before+(/\s$/.test(before)?after.replace(/^ /,''):after);
}
export const COMMAND_PLACEHOLDERS:Record<string,string>={
 '/versus':'Compare compounds, e.g. chlorobenzene vs bromobenzene',
 '/stepbystep':'Enter a biology problem to work through',
 '/practice':'Choose a topic for a practice question',
 '/calc':'Enter a calculation with quantities and units',
};
