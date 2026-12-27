'use strict';
// Shared by the main process and the web version (frontend/src/web). There is no arbitrary fetch IPC.
const UUID = /^[a-f0-9-]{36}$/;
const LEVELS = ['school', 'undergraduate', 'graduate'];
const QUIZ_SOURCES = ['flashcard', 'quiz', 'diagram_quiz'];
const TUTOR_ACTIONS = ['hint', 'show_solution', 'go_back', 'next', 'reset'];
const FSRS_RATINGS = ['again', 'hard', 'good', 'easy'];

const routes = Object.freeze({
  saveVisionConfig: ['PUT','/config/vision'], deleteVisionConfig: ['DELETE','/config/vision'], testVisionConnection: ['POST','/config/vision/test'],
  resolveCitation: ['POST','/references/resolve'],
  loadModels: ['POST','/config/models'], getConfig: ['GET','/config'], saveConfig: ['PUT','/config'],
  deleteKey: ['DELETE','/credentials'], testConnection: ['POST','/config/test'],
  listConversations: ['GET','/conversations'],
  proteinStructure: ['POST','/protein/structure'],
  getConversation: ['GET','/conversations/'], deleteConversation: ['DELETE','/conversations/'],
  listQuizzes: ['GET','/study/quizzes']
});

function extractUuid(payload, label) {
  const id = typeof payload === 'string' ? payload : payload && typeof payload === 'object' ? payload.id : '';
  if (typeof id !== 'string' || !UUID.test(id)) throw new Error(`Invalid ${label}.`);
  return id;
}

function resolveRoute(command, payload) {
  if (command === 'searchConversations') {
    if (typeof payload !== 'string' || payload.length > 200) throw new Error('Invalid search query.');
    return ['GET','/conversations/search?q='+encodeURIComponent(payload)];
  }
  if (command === 'rewindConversation') {
    if (!payload || !UUID.test(payload.id) || !UUID.test(payload.before_message_id)) throw new Error('Invalid retry request.');
    return ['POST','/conversations/'+payload.id+'/rewind'];
  }
  if (command === 'suggestQuestion') {
    // Legacy 'mechanism' mode is accepted here and coerced to 'balanced' in main.cjs.
    if (!payload || !UUID.test(payload.id) || !['concise','balanced','mechanism'].includes(payload.mode) || (payload.command && !/^[a-z]{2,20}$/.test(payload.command))) throw new Error('Invalid suggestion request.');
    return ['POST','/conversations/'+payload.id+'/suggest'];
  }
  if (command === 'updateConversation') {
    if (!payload || typeof payload.id !== 'string' || !UUID.test(payload.id) || typeof payload.title !== 'string' || !payload.title.trim() || payload.title.length > 80 || typeof payload.pinned !== 'boolean') throw new Error('Invalid conversation update.');
    return ['PATCH','/conversations/' + payload.id];
  }
  if (command === 'proteinStructure' && (!payload || typeof payload.pdb !== 'string' || !/^[0-9][A-Za-z0-9]{3}$/.test(payload.pdb))) throw new Error('Invalid PDB ID.');
  if(command==='resolveCitation'&&(!payload||typeof payload.citation!=='string'||payload.citation.length<15||payload.citation.length>600))throw new Error('Invalid citation request.');

  // Feature 1: Guide Me tutor mode
  if (command === 'tutorList') {
    if (payload == null) return ['GET', '/tutor/sessions'];
    if (typeof payload !== 'object') throw new Error('Invalid tutor session filter.');
    if (payload.conversation_id != null) {
      if (typeof payload.conversation_id !== 'string' || !UUID.test(payload.conversation_id)) throw new Error('Invalid conversation ID.');
      return ['GET', '/tutor/sessions?conversation_id=' + encodeURIComponent(payload.conversation_id)];
    }
    return ['GET', '/tutor/sessions'];
  }
  if (command === 'tutorStart') {
    if (!payload || typeof payload.question !== 'string' || !payload.question.trim() || payload.question.length > 4000) throw new Error('Invalid tutor question.');
    if (payload.conversation_id != null && (typeof payload.conversation_id !== 'string' || !UUID.test(payload.conversation_id))) throw new Error('Invalid conversation ID.');
    if (payload.level !== undefined && !LEVELS.includes(payload.level)) throw new Error('Invalid learner level.');
    return ['POST', '/tutor/sessions'];
  }
  if (command === 'tutorReply') {
    if (!payload || typeof payload.id !== 'string' || !UUID.test(payload.id) || typeof payload.text !== 'string' || !payload.text.trim() || payload.text.length > 4000) throw new Error('Invalid tutor reply.');
    return ['POST', '/tutor/sessions/' + payload.id + '/reply'];
  }
  if (command === 'tutorAction') {
    if (!payload || typeof payload.id !== 'string' || !UUID.test(payload.id) || !TUTOR_ACTIONS.includes(payload.action)) throw new Error('Invalid tutor action.');
    return ['POST', '/tutor/sessions/' + payload.id + '/action'];
  }

  // Feature 2: Flashcards, ts-fsrs review & quizzes
  if (command === 'listFlashcards') {
    const params = new URLSearchParams();
    if (payload != null) {
      if (typeof payload !== 'object') throw new Error('Invalid flashcard filter.');
      if (payload.due_only !== undefined) {
        if (typeof payload.due_only !== 'boolean') throw new Error('Invalid due_only filter.');
        params.set('due_only', String(payload.due_only));
      }
      if (payload.topic != null && payload.topic !== '') {
        if (typeof payload.topic !== 'string' || payload.topic.length > 120) throw new Error('Invalid flashcard topic.');
        params.set('topic', payload.topic);
      }
    }
    const qs = params.toString();
    return ['GET', '/study/flashcards' + (qs ? '?' + qs : '')];
  }
  if (command === 'createFlashcard') {
    if (!payload || typeof payload.topic !== 'string' || !payload.topic.trim() || payload.topic.length > 120 || typeof payload.front !== 'string' || !payload.front.trim() || payload.front.length > 600 || typeof payload.back !== 'string' || !payload.back.trim() || payload.back.length > 1500) throw new Error('Invalid flashcard payload.');
    if (payload.hint !== undefined && (typeof payload.hint !== 'string' || payload.hint.length > 400)) throw new Error('Invalid flashcard hint.');
    if (payload.conversation_id != null && (typeof payload.conversation_id !== 'string' || !UUID.test(payload.conversation_id))) throw new Error('Invalid conversation ID.');
    return ['POST', '/study/flashcards'];
  }
  if (command === 'generateFlashcards') {
    if (!payload || typeof payload !== 'object') throw new Error('Invalid flashcard generation request.');
    const hasTopic = typeof payload.topic === 'string' && payload.topic.trim().length > 0 && payload.topic.length <= 120;
    const hasCid = typeof payload.conversation_id === 'string' && UUID.test(payload.conversation_id);
    if (!hasTopic && !hasCid) throw new Error('Provide a valid topic or conversation ID.');
    if (payload.topic != null && (typeof payload.topic !== 'string' || payload.topic.length > 120)) throw new Error('Invalid topic.');
    if (payload.conversation_id != null && (typeof payload.conversation_id !== 'string' || !UUID.test(payload.conversation_id))) throw new Error('Invalid conversation ID.');
    if (payload.count !== undefined && (!Number.isInteger(payload.count) || payload.count < 1 || payload.count > 20)) throw new Error('Invalid flashcard count.');
    if (payload.level !== undefined && !LEVELS.includes(payload.level)) throw new Error('Invalid learner level.');
    return ['POST', '/study/flashcards/generate'];
  }
  if (command === 'reviewFlashcard') {
    if (!payload || typeof payload.id !== 'string' || !UUID.test(payload.id) || !FSRS_RATINGS.includes(payload.rating) || !payload.fsrs || typeof payload.fsrs !== 'object') throw new Error('Invalid flashcard review payload.');
    return ['POST', '/study/flashcards/' + payload.id + '/review'];
  }
  if (command === 'deleteFlashcard') {
    return ['DELETE', '/study/flashcards/' + extractUuid(payload, 'flashcard ID')];
  }
  if (command === 'generateQuiz') {
    if (!payload || typeof payload !== 'object') throw new Error('Invalid quiz generation request.');
    const hasTopic = typeof payload.topic === 'string' && payload.topic.trim().length > 0 && payload.topic.length <= 120;
    const hasCid = typeof payload.conversation_id === 'string' && UUID.test(payload.conversation_id);
    if (!hasTopic && !hasCid) throw new Error('Provide a valid topic or conversation ID.');
    if (payload.topic != null && (typeof payload.topic !== 'string' || payload.topic.length > 120)) throw new Error('Invalid topic.');
    if (payload.conversation_id != null && (typeof payload.conversation_id !== 'string' || !UUID.test(payload.conversation_id))) throw new Error('Invalid conversation ID.');
    if (payload.count !== undefined && (!Number.isInteger(payload.count) || payload.count < 1 || payload.count > 15)) throw new Error('Invalid quiz question count.');
    if (payload.question_types !== undefined && !['mixed', 'mcq', 'short_answer'].includes(payload.question_types)) throw new Error('Invalid question type filter.');
    if (payload.level !== undefined && !LEVELS.includes(payload.level)) throw new Error('Invalid learner level.');
    return ['POST', '/study/quizzes/generate'];
  }
  if (command === 'gradeQuizQuestion') {
    if (!payload || typeof payload.id !== 'string' || !UUID.test(payload.id) || typeof payload.question_id !== 'string' || !payload.question_id.trim() || payload.question_id.length > 100) throw new Error('Invalid quiz grading payload.');
    if (payload.answer != null && (typeof payload.answer !== 'string' || payload.answer.length > 4000)) throw new Error('Invalid short answer.');
    if (payload.self_grade != null && !['correct', 'partial', 'incorrect'].includes(payload.self_grade)) throw new Error('Invalid self-grade value.');
    return ['POST', '/study/quizzes/' + payload.id + '/grade-question'];
  }
  if (command === 'completeQuiz') {
    if (!payload || typeof payload.id !== 'string' || !UUID.test(payload.id) || !Array.isArray(payload.results) || payload.results.length < 1 || payload.results.length > 50) throw new Error('Invalid quiz completion payload.');
    return ['POST', '/study/quizzes/' + payload.id + '/complete'];
  }
  if (command === 'deleteQuiz') {
    return ['DELETE', '/study/quizzes/' + extractUuid(payload, 'quiz ID')];
  }

  // Feature 4: Mastery & Progress
  if (command === 'getMastery') {
    const params = new URLSearchParams();
    if (payload != null) {
      if (typeof payload !== 'object') throw new Error('Invalid mastery filter.');
      if (payload.source != null) {
        if (!QUIZ_SOURCES.includes(payload.source)) throw new Error('Invalid mastery source.');
        params.set('source', payload.source);
      }
      if (payload.limit !== undefined) {
        if (!Number.isInteger(payload.limit) || payload.limit < 1 || payload.limit > 100) throw new Error('Invalid mastery limit.');
        params.set('limit', String(payload.limit));
      }
    }
    const qs = params.toString();
    return ['GET', '/mastery' + (qs ? '?' + qs : '')];
  }
  if (command === 'recordQuizResult') {
    if (!payload || typeof payload.topic !== 'string' || !payload.topic.trim() || payload.topic.length > 200 || !QUIZ_SOURCES.includes(payload.source) || !Number.isInteger(payload.total) || payload.total < 1 || payload.total > 10000 || !Number.isInteger(payload.correct) || payload.correct < 0 || payload.correct > payload.total) throw new Error('Invalid quiz result payload.');
    return ['POST', '/mastery/results'];
  }
  if (command === 'clearMastery') {
    if (payload != null) {
      if (typeof payload !== 'object') throw new Error('Invalid clear mastery payload.');
      if (payload.topic != null && payload.topic !== '') {
        if (typeof payload.topic !== 'string' || payload.topic.length > 200) throw new Error('Invalid topic.');
        return ['DELETE', '/mastery/results?topic=' + encodeURIComponent(payload.topic)];
      }
    }
    return ['DELETE', '/mastery/results'];
  }

  const route = routes[command];
  if (!route) throw new Error('Unsupported desktop command.');
  if (command === 'getConversation' || command === 'deleteConversation') {
    if (typeof payload !== 'string' || !UUID.test(payload)) throw new Error('Invalid conversation ID.');
    return [route[0], route[1] + payload];
  }
  return route;
}
// Only the fields a command needs are passed on.
function requestBody(command, payload) {
  if (command === 'resolveCitation') return {citation:payload.citation};
  if (command === 'rewindConversation') return {before_message_id:payload.before_message_id};
  if (command === 'suggestQuestion') {
    const mode = payload.mode === 'mechanism' ? 'balanced' : payload.mode;
    const cmd = ['versus','stepbystep','practice','calc'].includes(payload.command) ? payload.command : '';
    return {mode, command: cmd};
  }
  if (command === 'updateConversation') return {title:payload.title,pinned:payload.pinned,...(typeof payload.archived==='boolean'?{archived:payload.archived}:{})};
  if (command === 'proteinStructure') return {pdb:payload.pdb};
  if (['saveConfig','saveVisionConfig','loadModels','tutorStart','createFlashcard','generateFlashcards','generateQuiz','recordQuizResult'].includes(command)) return payload;
  if (command === 'tutorReply') return {text:payload.text};
  if (command === 'tutorAction') return {action:payload.action};
  if (command === 'reviewFlashcard') return {rating:payload.rating,fsrs:payload.fsrs};
  if (command === 'gradeQuizQuestion') {
    const {id:_id, ...rest} = payload;
    return rest;
  }
  if (command === 'completeQuiz') return {results:payload.results};
  return undefined;
}
module.exports = { resolveRoute, requestBody };
