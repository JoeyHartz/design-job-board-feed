// Create, update or close the "Skills to review" issue from reports/skill-approvals.md.
// Used by the Skill approvals and Daily maintenance workflows (actions/github-script).
// The issue lists every proposed skill. The approvers are only mentioned (and so
// notified) when a skill reaches the number of postings set in config/board.json
// skillApproval.notifyAtPostings, which the list carries in its "notify:" comment.
module.exports = async ({ github, context }) => {
  const fs = require('fs');
  const board = JSON.parse(fs.readFileSync('config/board.json', 'utf8'));
  const cfg = board.skillApproval || {};
  const label = cfg.issueLabel || 'skills-to-review';
  const approvers = ((board.approval || {}).approvers || []).map(a => '@' + a).join(' ');
  let body = fs.readFileSync('reports/skill-approvals.md', 'utf8');
  const listed = b => new Set([...(b || '').matchAll(/^\s*[-*]\s+\[[ xX]\]\s+Reject\s+`([^`]+)`/gm)].map(m => m[1]));
  const notify = b => new Set((((b || '').match(/<!-- notify: ([^>]*?) -->/) || [])[1] || '').split(',').filter(Boolean));
  const now = listed(body);
  const title = `Skills to review (${now.size})`;

  try { await github.rest.issues.getLabel({ ...context.repo, name: label }); }
  catch (e) { await github.rest.issues.createLabel({ ...context.repo, name: label, color: '1d76db' }); }
  const open = (await github.rest.issues.listForRepo({ ...context.repo, state: 'open', labels: label })).data;
  const issue = open[0];

  if (now.size === 0) {
    if (issue) {
      await github.rest.issues.update({ ...context.repo, issue_number: issue.number, title, body,
                                        state: 'closed', state_reason: 'completed' });
    }
    return;
  }
  // Keep the boxes a person has ticked but not applied yet, so a refresh in the
  // middle of a review doesn't wipe them. "Apply my choices" itself always resets.
  if (issue) {
    const choice = /^(\s*[-*]\s+)\[[xX]\](\s+(?:Add|Reject)\s+`[^`]+`.*)$/gm;
    const ticked = new Set([...(issue.body || '').matchAll(choice)].map(m => m[2].trim()));
    if (ticked.size) {
      body = body.replace(/^(\s*[-*]\s+)\[ \](\s+(?:Add|Reject)\s+`[^`]+`.*)$/gm,
        (line, a, b) => ticked.has(b.trim()) ? `${a}[x]${b}` : line);
    }
  }
  const before = issue ? notify(issue.body) : new Set();
  const added = [...notify(body)].filter(k => !before.has(k));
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
      body: `${approvers} ${added.length} proposed skill${added.length > 1 ? 's' : ''} to review: ${added.map(a => '`' + a + '`').join(', ')}` });
  }
};
