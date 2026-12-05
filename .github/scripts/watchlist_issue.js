// Create, update or close the "Watchlist changes to review" issue from reports/watchlist-approvals.md.
// Used by the Watchlist approvals workflow (actions/github-script), which runs when an
// approver ticks "Apply my choices" or when someone runs it by hand, and by the Monday run of
// Daily maintenance after scripts/discover_new_employers.py queues new-employer proposals.
// Ticks are applied only by the Watchlist approvals workflow, which checks the approver.
// Mentions the approvers when a new batch appears, so they get a notification.
module.exports = async ({ github, context }) => {
  const fs = require('fs');
  const board = JSON.parse(fs.readFileSync('config/board.json', 'utf8'));
  const label = 'watchlist-changes';
  const approvers = ((board.approval || {}).approvers || []).map(a => '@' + a).join(' ');
  let body = fs.readFileSync('reports/watchlist-approvals.md', 'utf8');
  const listed = b => new Set([...(b || '').matchAll(/^\s*[-*]\s+\[[ xX]\]\s+Approve\s+`([^`]+)`/gm)].map(m => m[1]));
  const waiting = /\*\*Waiting for the routine\.\*\*/.test(body);
  const now = listed(body);
  const title = waiting ? 'Watchlist changes to review (waiting for the routine)' : `Watchlist changes to review (${now.size})`;

  try { await github.rest.issues.getLabel({ ...context.repo, name: label }); }
  catch (e) { await github.rest.issues.createLabel({ ...context.repo, name: label, color: '0e8a16' }); }
  const open = (await github.rest.issues.listForRepo({ ...context.repo, state: 'open', labels: label })).data;
  const issue = open[0];

  if (now.size === 0 && !waiting) {
    if (issue) {
      await github.rest.issues.update({ ...context.repo, issue_number: issue.number, title, body,
                                        state: 'closed', state_reason: 'completed' });
    }
    return;
  }
  // Keep boxes ticked but not applied yet, so a refresh mid-review doesn't wipe them.
  // "Apply my choices" itself always resets.
  if (issue) {
    const choice = /^(\s*[-*]\s+)\[[xX]\](\s+(?:Approve|Reject|Decide later)\s+`[^`]+`.*)$/gm;
    const ticked = new Set([...(issue.body || '').matchAll(choice)].map(m => m[2].trim()));
    if (ticked.size) {
      body = body.replace(/^(\s*[-*]\s+)\[ \](\s+(?:Approve|Reject|Decide later)\s+`[^`]+`.*)$/gm,
        (line, a, b) => ticked.has(b.trim()) ? `${a}[x]${b}` : line);
    }
  }
  const before = issue ? listed(issue.body) : new Set();
  const added = [...now].filter(id => !before.has(id));
  let number;
  if (issue) {
    number = issue.number;
    if (issue.body !== body || issue.title !== title) {
      await github.rest.issues.update({ ...context.repo, issue_number: number, title, body });
    }
  } else {
    number = (await github.rest.issues.create({ ...context.repo, title, labels: [label], body })).data.number;
  }
  if (added.length) {
    await github.rest.issues.createComment({ ...context.repo, issue_number: number,
      body: `${approvers} ${added.length} watchlist change${added.length > 1 ? 's' : ''} to review.` });
  }
};
