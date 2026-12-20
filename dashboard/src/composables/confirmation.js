// A QUESTION PUT TO THE TENANT, answered in Junior Bay's own dialog (components/shared/ConfirmDialog.vue),
// never the browser's `confirm()` (author, 2026-12-20; CLAUDE.md "Dashboard dialogs").
//
// The browser's dialog could be awaited in one line, which is why it kept being reached for. This is the
// same one line over the application's dialog: `await asking.ask({...})` resolves true or false when the
// tenant answers. It is NOT a modal: the component that asks renders the existing ConfirmDialog from
// `holder.pending` and calls `answer`.
//
//   const question = reactive({ pending: null });
//   const asking = createAsk(question);
//   if (!(await asking.ask({ title: "Cancel this session?", message, confirmLabel: "Cancel session" }))) return;
//
//   <ConfirmDialog :open="!!question.pending" :title="question.pending?.title" ...
//                  @cancel="asking.answer(false)" @confirm="asking.answer(true)">
//
// No Vue and no DOM here, so tests run it in Node. `holder` is any object; a component passes a reactive one.
//
// ONE QUESTION AT A TIME, ANSWERED ONCE. A second `ask` while one is open is refused (false): it is a
// second click on the button that opened the first, and must not stack a dialog or run the action twice.
// A second `answer` (a double-click on Confirm) does nothing: the promise has already resolved.
//
// A THIRD ANSWER, for the few questions that have one ("Save and return", "Discard changes", "Keep
// editing"). A question that sets `otherLabel` gets a third button, and `other()` resolves the string
// "other". Every question without it is exactly as before: two buttons, true or false.
export function createAsk(holder = { pending: null }) {
  let settle = null;
  return {
    holder,
    ask(question = {}) {
      if (settle) return Promise.resolve(false);
      return new Promise((resolve) => {
        settle = resolve;
        holder.pending = {
          title: "Are you sure?", message: "", facts: [], notice: "", lists: [],
          confirmLabel: "Confirm", cancelLabel: "Cancel", otherLabel: "", danger: false, ...question,
        };
      });
    },
    other() {
      if (!settle || !holder.pending?.otherLabel) return;
      const resolve = settle;
      settle = null;
      holder.pending = null;
      resolve("other");
    },
    answer(yes) {
      if (!settle) return;
      const resolve = settle;
      settle = null;
      holder.pending = null;
      resolve(Boolean(yes));
    },
  };
}
