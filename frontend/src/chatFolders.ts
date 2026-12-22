// Chat folders are kept on this computer, separately for each account.
export interface FolderData {key:string;folders:string[];chatFolders:Record<string,string>}

const names=(key:string)=>key?[`bioez-folders:${key}`,`bioez-chat-folders:${key}`]:['bioez-folders','bioez-chat-folders'];

function read(key:string):FolderData|null{
  try{
    const [list,map]=names(key).map(name=>localStorage.getItem(name));
    if(list===null&&map===null)return null;
    const folders:unknown=JSON.parse(list||'[]'),chatFolders:unknown=JSON.parse(map||'{}');
    return {key,
      folders:Array.isArray(folders)?folders.filter((x):x is string=>typeof x==='string'&&!!x.trim()):[],
      chatFolders:chatFolders&&typeof chatFolders==='object'?chatFolders as Record<string,string>:{}};
  }catch{return null;}
}

export function saveFolders({key,folders,chatFolders}:FolderData){
  try{const [list,map]=names(key);localStorage.setItem(list,JSON.stringify(folders));localStorage.setItem(map,JSON.stringify(chatFolders));}catch{/* storage unavailable */}
}

/** Folders made before accounts were separate go to the first account that opens them. */
export function loadFolders(key:string):FolderData{
  const saved=read(key);
  if(saved)return saved;
  const earlier=key?read(''):null;
  if(!earlier)return {key,folders:[],chatFolders:{}};
  const mine={...earlier,key};
  saveFolders(mine);
  try{names('').forEach(name=>localStorage.removeItem(name));}catch{/* storage unavailable */}
  return mine;
}
