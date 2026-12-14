// Lets any page open the chat assistant with a question, and tell it who is asking.
let context = ''

/** One sentence about the student (exam, rank, category), sent with each question. */
export const setAssistantContext = text => { context = text || '' }
export const assistantContext = () => context

/** Open the assistant. With a question it asks straight away; `compare` adds the seats being compared. */
export const askAssistant = (question = '', compare = null) =>
  window.dispatchEvent(new CustomEvent('eduguide:ask', {detail: {question, compare}}))
