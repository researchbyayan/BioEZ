const {test}=require('node:test');
const assert=require('node:assert/strict');
const {resolveRoute}=require('./protocol.cjs');
test('IPC only permits explicit routes and valid conversation IDs',()=>{
  assert.deepEqual(resolveRoute('getConfig'),['GET','/config']);
  assert.throws(()=>resolveRoute('arbitraryFetch'));
  assert.throws(()=>resolveRoute('getConversation','../../credentials'));
  assert.throws(()=>resolveRoute('rewindConversation',{id:'../../credentials',before_message_id:'bad'}));
  assert.deepEqual(resolveRoute('searchConversations','C# + O'),['GET','/conversations/search?q=C%23%20%2B%20O']);
  assert.throws(()=>resolveRoute('updateConversation',{id:'../../credentials',title:'Name',pinned:true}));
  assert.deepEqual(resolveRoute('updateConversation',{id:'12345678-1234-1234-1234-123456789abc',title:'Name',pinned:true}),['PATCH','/conversations/12345678-1234-1234-1234-123456789abc']);
  assert.deepEqual(resolveRoute('getConversation','12345678-1234-1234-1234-123456789abc'),['GET','/conversations/12345678-1234-1234-1234-123456789abc']);
  assert.deepEqual(resolveRoute('suggestQuestion',{id:'12345678-1234-1234-1234-123456789abc',mode:'balanced'}),['POST','/conversations/12345678-1234-1234-1234-123456789abc/suggest']);
  assert.deepEqual(resolveRoute('suggestQuestion',{id:'12345678-1234-1234-1234-123456789abc',mode:'mechanism'}),['POST','/conversations/12345678-1234-1234-1234-123456789abc/suggest']);
  assert.throws(()=>resolveRoute('suggestQuestion',{id:'12345678-1234-1234-1234-123456789abc',mode:'unknown'}));
});
test('3D structure requests carry only a bounded SMILES string',()=>{
  assert.deepEqual(resolveRoute('structure3d',{smiles:'CCO'}),['POST','/structure/3d']);
  assert.throws(()=>resolveRoute('structure3d',{smiles:'C'.repeat(2001)}));
  assert.throws(()=>resolveRoute('structure3d','CCO'));
  assert.deepEqual(resolveRoute('proteinStructure',{pdb:'4HHB'}),['POST','/protein/structure']);
  assert.throws(()=>resolveRoute('proteinStructure',{pdb:'../x'}));
});

test('publication resolution accepts bounded citation text only',()=>{
  assert.deepEqual(resolveRoute('resolveCitation',{citation:'An explicit article title'}),['POST','/references/resolve']);
  assert.throws(()=>resolveRoute('resolveCitation',{citation:'short'}));
  assert.throws(()=>resolveRoute('resolveCitation',{citation:'x'.repeat(601)}));
  assert.throws(()=>resolveRoute('resolveCitation',{url:'https://example.org'}));
});

test('study, tutor, diagram quiz, and mastery commands validate IDs and payloads',()=>{
  const id='12345678-1234-1234-1234-123456789abc';
  assert.deepEqual(resolveRoute('tutorList'),['GET','/tutor/sessions']);
  assert.deepEqual(resolveRoute('tutorList',{conversation_id:id}),['GET','/tutor/sessions?conversation_id='+id]);
  assert.deepEqual(resolveRoute('tutorStart',{question:'How does ATP synthase work?',level:'undergraduate'}),['POST','/tutor/sessions']);
  assert.deepEqual(resolveRoute('tutorReply',{id,text:'Proton gradient'}),['POST','/tutor/sessions/'+id+'/reply']);
  assert.deepEqual(resolveRoute('tutorAction',{id,action:'hint'}),['POST','/tutor/sessions/'+id+'/action']);
  assert.throws(()=>resolveRoute('tutorAction',{id,action:'reveal_everything'}));
  assert.throws(()=>resolveRoute('tutorReply',{id:'../bad',text:'hi'}));

  assert.deepEqual(resolveRoute('listFlashcards',{due_only:true,topic:'Mitosis'}),['GET','/study/flashcards?due_only=true&topic=Mitosis']);
  assert.deepEqual(resolveRoute('generateFlashcards',{topic:'Mitosis',count:5}),['POST','/study/flashcards/generate']);
  assert.throws(()=>resolveRoute('generateFlashcards',{}));
  assert.deepEqual(resolveRoute('reviewFlashcard',{id,rating:'good',fsrs:{due:'2026-01-01T00:00:00Z'}}),['POST','/study/flashcards/'+id+'/review']);
  assert.deepEqual(resolveRoute('deleteFlashcard',id),['DELETE','/study/flashcards/'+id]);
  assert.deepEqual(resolveRoute('listQuizzes'),['GET','/study/quizzes']);
  assert.deepEqual(resolveRoute('generateQuiz',{conversation_id:id,count:4,question_types:'mixed'}),['POST','/study/quizzes/generate']);
  assert.deepEqual(resolveRoute('gradeQuizQuestion',{id,question_id:'q1',selected_index:0}),['POST','/study/quizzes/'+id+'/grade-question']);
  assert.deepEqual(resolveRoute('completeQuiz',{id,results:[{question_id:'q1',correct:true}]}),['POST','/study/quizzes/'+id+'/complete']);
  assert.throws(()=>resolveRoute('completeQuiz',{id,results:[]}));


  assert.deepEqual(resolveRoute('getMastery'),['GET','/mastery']);
  assert.deepEqual(resolveRoute('getMastery',{source:'diagram_quiz',limit:10}),['GET','/mastery?source=diagram_quiz&limit=10']);
  assert.deepEqual(resolveRoute('recordQuizResult',{topic:'Skeleton',source:'diagram_quiz',correct:3,total:4}),['POST','/mastery/results']);
  assert.deepEqual(resolveRoute('clearMastery'),['DELETE','/mastery/results']);
  assert.throws(()=>resolveRoute('recordQuizResult',{topic:'Skeleton',source:'invalid',correct:1,total:1}));
});
