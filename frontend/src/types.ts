export type ProviderName = 'openai' | 'anthropic' | 'gemini' | 'compatible' | 'ollama';
export interface Config {provider:ProviderName;model:string;endpoint:string;api_key?:string;auth_mode?:'api_key'|'none';fallbacks?:string[]}
export interface ConfigState {vision_config?:Config|null;vision_has_key?:boolean;config:Config|null;has_key:boolean;warning:string;ready?:boolean;image_support?:'supported'|'unsupported'|'unknown';saved_keys?:Partial<Record<string,boolean>>;vision_saved_keys?:Partial<Record<string,boolean>>}
export interface Molecule {name?:string;molecule_id?:string;label?:string;formula?:string;iupac_name?:string;svg?:string;smiles?:string;properties?:[string,string][];source?:{label:string;url:string};interpreted?:string;name_source?:'local'|'model'|'unavailable'}
export type Block = {id:string;references?:{title:string;url?:string;provenance:string}[]} & (
  | {type:'markdown';text:string}
  | ({type:'molecule'} & Molecule)
  | {type:'reaction';reactants?:Molecule[];products?:Molecule[];reagents?:string;conditions?:string;caption?:string;arrow?:string;svg?:string}
  | {type:'mechanism';caption?:string;steps:{label?:string;svg?:string|null}[]}
  | {type:'resonance';caption?:string;contributors:{label?:string;svg?:string|null}[];hybrid?:{svg?:string|null;label?:string}|null}
  | {type:'clarification';question:string;options:string[]}
  | {type:'error';text:string}
  | {type:'sequence';kind:'dna'|'rna'|'protein';label:string;sequence:string;length:number;facts:[string,string][];reverse_complement?:string;transcript?:string;translation?:string;source:string}
  | {type:'rna_fold';label:string;sequence:string;structure:string;mfe:number;pairs:number;svg:string;source:string}
  | {type:'gene_map';title:string;accession:string;length:number;features:{name:string;start:number;end:number;strand:number;kind:string}[];svg:string;source:string}
  | {type:'primers';primers:{name:string;sequence:string;length:number;tm:number;gc:number;hairpin_dg:number|null;self_dimer_dg:number|null}[];pair:{tm_difference:number;cross_dimer_dg:number|null}|null;source:string}
  | {type:'diagram';name:string;caption:string;title:string;focus?:string;focus_label?:string;cut?:''|'ts'|'ls';kind:'model'|'section';section:string;group:string}
  | {type:'protein';label:string;uniprot?:string;name?:string;gene?:string;organism?:string;length?:number;function?:string;location?:string;pdb?:string;pdb_title?:string;method?:string;resolution?:number|null;source:string}
);
export interface ImageAttachment {name:string;mime:'image/png';data:string;dataUrl?:string}
export interface UserContent {command?:string|null;text:string;images:ImageAttachment[]}
export interface Message {id:string;role:'user'|'assistant';content:string|UserContent|Block[];response_style?:'balanced'|'concise'|'tutor'|'mechanism';follow_ups?:string[];draft?:string}
export interface Conversation {id:string;title:string;updated:string;pinned?:boolean;archived?:boolean;snippet?:string}
export interface ChatEvent {type:'start'|'status'|'draft'|'draft_delta'|'block'|'done'|'error'|'finished';text?:string;delta?:string;conversation_id?:string;user_id?:string;message?:string;block?:Block;message_id?:string;follow_ups?:string[]}
export interface UserProfile{
  name:string;
  birth_year:number;
  country:string;
  school?:string;
  level:'school'|'undergraduate'|'graduate';
  consent_version:string;
  consent_at:string;
  updates_opt_in:boolean;
}
export interface WhisperStatus {
  available:boolean;
  state?:'ready'|'missing'|'downloading'|'checking'|'unpacking'|'error'|'unavailable';
  model:string|null;
  percent?:number;
  received?:number;
  total?:number;
  message?:string;
}
export interface ModelLoadResult {
  ok:boolean;
  data?:Uint8Array;
  cancelled?:boolean;
  message?:string;
}
export interface ModelDownloadStatus {
  id:string;
  state:'checking'|'downloading'|'ready'|'error'|'cancelled';
  percent?:number;
  received?:number;
  total?:number;
  message?:string;
}
export interface DeviceInfo {platform:string;arch:string;osRelease:string;totalMemGB:number;cpuCores:number;locale:string;timezone:string;recommendedLocalModel:string}
export interface Bridge {
  platform?:string;
  /** Web only: why a sign-in that left the page did not finish. */
  takeSignInProblem?():string;
  appInfo?():Promise<import('./About').AppInformation>;
  deviceInfo?():Promise<DeviceInfo>;
  credits?():Promise<{entries:import('./About').Credit[]}>;
  license?(id:string):Promise<string>;
  openCreditSource?(id:string):Promise<unknown>;
  checkUpdates?():Promise<import('./About').UpdateResult>;
  downloadUpdate?():Promise<void>;
  installUpdate?():Promise<void>;
  onUpdate?(callback:(value:import('./UpdateCard').UpdateState)=>void):()=>void;

  appearance():Promise<{reducedTransparency:boolean}>;
  saveText(text:string):Promise<boolean>;
  openLink?(url:string):Promise<boolean>;
  openReference?(url:string):Promise<boolean>;
  signInOpenRouter?():Promise<ConfigState>;
  request(command:'updateConversation',payload:{id:string;title:string;pinned:boolean;archived?:boolean}):Promise<{ok:boolean}>;
  request(command:'searchConversations',query:string):Promise<Conversation[]>;
  request(command:'resolveCitation',payload:{citation:string}):Promise<{status:'matched'|'unmatched'|'unavailable';title?:string;url?:string;citation?:string;provenance?:string}>;
  request(command:'proteinStructure',payload:{pdb:string}):Promise<{pdb:string;data:string}>;
  request(command:'suggestQuestion',payload:{id:string;mode:'concise'|'balanced';command?:string}):Promise<{question:string}>;
  request(command:'rewindConversation',payload:{id:string;before_message_id:string}):Promise<{id:string;messages:Message[]}>;
  windowAction(action:'minimize'|'toggle-maximize'|'toggle-fullscreen'|'close'|'repaint'):Promise<boolean>;
  zoom?(action:'in'|'out'|'reset'):Promise<number>;
  whisperStatus?():Promise<WhisperStatus>;
  whisperDownload?():Promise<WhisperStatus>;
  whisperCancel?():Promise<WhisperStatus>;
  onWhisperStatus?(callback:(status:WhisperStatus)=>void):()=>void;
  transcribe?(wavBase64:string):Promise<{text:string}>;
  loadModel?(id:string):Promise<ModelLoadResult>;
  cancelModel?(id:string):Promise<{ok:boolean}>;
  onModelStatus?(callback:(status:ModelDownloadStatus)=>void):()=>void;
  onShellAction?(listener:(action:'new-chat')=>void):()=>void;
  account?():Promise<{method:'google'|'email'|'publik'|'test'|null;account_key?:string;google_ready:boolean;publik_ready?:boolean;profile_complete?:boolean;name?:string;email?:string;expired?:boolean;trial?:{left:number;started:boolean}}>;
  cancelSignIn?():Promise<void>;
  signIn?(method:'google'|'email'|'publik',credentials?:{email:string;password:string;mode:'login'|'signup'}):Promise<{ok:boolean;code?:string;message?:string;config?:ConfigState}>;
  resetPassword?(email:string):Promise<{ok:boolean;message?:string}>;
  sendVerificationEmail?(email:string):Promise<{ok:boolean;message?:string}>;
  signOut?():Promise<{ok:boolean}>;
  exportData?():Promise<{ok:boolean;canceled?:boolean}>;
  deleteAllChats?():Promise<{ok:boolean}>;
  deleteAccount?(confirmText:string):Promise<{ok:boolean;message?:string}>;
  getProfile?():Promise<UserProfile|null>;
  saveProfile?(profile:UserProfile):Promise<{ok:boolean;blocked?:boolean;message?:string}>;
  publikPlan?():Promise<{choice:'publik'|'own_key'|null}>;
  publikStatus?():Promise<{base_url:string;choice:'publik'|'own_key'|null;signed_in:boolean;used_percent:number|null;plan:string|null}>;
  publikUse?(use:boolean):Promise<ConfigState>;
  onHistoryChanged?(listener:()=>void):()=>void;
  pickImage():Promise<ImageAttachment|null>;
  request(command:'loadModels',payload:{credential_slot?:'chat'|'vision';api_key?:string;provider?:'gemini'|'ollama'|'compatible'|'openai'|'anthropic';endpoint?:string;auth_mode?:'api_key'|'none'}):Promise<{models:{id:string;label:string;free_tier?:boolean}[]}>;
  request(command:'getConfig'):Promise<ConfigState>;
  request(command:'saveConfig'|'saveVisionConfig',payload:Config):Promise<ConfigState>;
  request(command:'saveVisionConfig',payload:Config):Promise<ConfigState>;
  request(command:'deleteVisionConfig'):Promise<ConfigState>;
  request(command:'testVisionConnection'):Promise<{ok:boolean}>;
  request(command:'deleteKey'|'deleteVisionConfig'):Promise<ConfigState>;
  request(command:'testConnection'|'testVisionConnection'):Promise<{ok:boolean}>;
  request(command:'listConversations'):Promise<Conversation[]>;
  request(command:'getConversation',id:string):Promise<{id:string;messages:Message[]}>;
  request(command:'deleteConversation',id:string):Promise<{ok:boolean}>;
  request(command:'tutorList',payload?:{conversation_id?:string|null}):Promise<import('./tutor').TutorSessionState[]>;
  request(command:'tutorStart',payload:{question:string;conversation_id?:string|null;level?:'school'|'undergraduate'|'graduate'}):Promise<import('./tutor').TutorTurnResponse>;
  request(command:'tutorReply',payload:{id:string;text:string}):Promise<import('./tutor').TutorTurnResponse>;
  request(command:'tutorAction',payload:{id:string;action:import('./tutor').TutorNavAction}):Promise<import('./tutor').TutorTurnResponse>;
  request(command:'listFlashcards',payload?:{due_only?:boolean;topic?:string}):Promise<import('./fsrsSchedule').FlashcardListResponse>;
  request(command:'createFlashcard',payload:{topic:string;front:string;back:string;hint?:string;conversation_id?:string|null}):Promise<{card:import('./fsrsSchedule').Flashcard}>;
  request(command:'generateFlashcards',payload:{topic?:string;conversation_id?:string|null;count?:number;level?:'school'|'undergraduate'|'graduate'}):Promise<{topic:string;cards:import('./fsrsSchedule').Flashcard[];count:number}>;
  request(command:'reviewFlashcard',payload:{id:string;rating:import('./fsrsSchedule').ReviewRating;fsrs:import('./fsrsSchedule').StoredFsrsState}):Promise<{card:import('./fsrsSchedule').Flashcard;result:unknown}>;
  request(command:'deleteFlashcard',payload:string|{id:string}):Promise<{ok:boolean}>;
  request(command:'listQuizzes'):Promise<{quizzes:import('./fsrsSchedule').StudyQuiz[]}>;
  request(command:'generateQuiz',payload:{topic?:string;conversation_id?:string|null;count?:number;question_types?:'mixed'|'mcq'|'short_answer';level?:'school'|'undergraduate'|'graduate'}):Promise<{quiz:import('./fsrsSchedule').StudyQuiz}>;
  request(command:'gradeQuizQuestion',payload:{id:string;question_id:string;selected_index?:number;answer?:string;self_grade?:'correct'|'partial'|'incorrect'}):Promise<import('./fsrsSchedule').QuestionGradeResult>;
  request(command:'completeQuiz',payload:{id:string;results:unknown[]}):Promise<import('./fsrsSchedule').QuizCompletionResult>;
  request(command:'deleteQuiz',payload:string|{id:string}):Promise<{ok:boolean}>;
  request(command:'getMastery',payload?:{source?:import('./mastery').QuizSource;limit?:number}):Promise<import('./mastery').MasterySummary>;
  request(command:'recordQuizResult',payload:{topic:string;source:import('./mastery').QuizSource;correct:number;total:number;details?:Record<string,unknown>|null}):Promise<import('./mastery').QuizResultItem>;
  request(command:'clearMastery',payload?:{topic?:string}):Promise<{ok:boolean;deleted:number}>;
  chat(payload:{command?:string|null;text:string;images:ImageAttachment[];conversation_id:string|null;response_style?:'balanced'|'concise';level?:'school'|'undergraduate'|'graduate'}):Promise<void>;
  cancel():Promise<void>;
  saveImage(payload:{format:'svg'|'png';data:string}):Promise<boolean>;
  onEvent(callback:(event:ChatEvent)=>void):()=>void;
  onBackdrop?(callback:(value:'light'|'dark')=>void):()=>void;
}
declare global {interface Window {bioez:Bridge} const __APP_VERSION__:string;const __BUILD__:string}
