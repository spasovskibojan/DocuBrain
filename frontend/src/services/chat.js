import api from './api';
import { errorMessage } from './errors';

// Kept outside the chat page, because the user can leave it and return before the answer arrives
let pendingQuestion = null;

async function requestAnswer(question, documentId) {
  try {
    const { data } = await api.post('/query/ask', { question, document_id: documentId });
    return { role: 'ai', content: data.answer, sources: data.sources };
  } catch (err) {
    const content = errorMessage(err, 'Sorry, I encountered an error answering that.');
    return { role: 'ai', content, sources: null, failed: true };
  }
}

export async function askQuestion(question, documentId) {
  const pending = {
    question,
    token: localStorage.getItem('token'),
    reply: requestAnswer(question, documentId),
  };
  pendingQuestion = pending;
  const reply = await pending.reply;
  if (pendingQuestion === pending) pendingQuestion = null;
  return reply;
}

export function getPendingQuestion() {
  const isSameUser = pendingQuestion?.token === localStorage.getItem('token');
  return isSameUser ? pendingQuestion : null;
}
