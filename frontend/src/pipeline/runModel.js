/**
 * Turns the GET /logs response (events → managers → jobs → operations) into
 * one node shape shared by every level, so the pipeline health page can list,
 * draw and navigate any level with the same components.
 *
 * Node: { key, level, id, name, status, startTime, endTime, errorMessage,
 *         details, parent, children }
 *   key      'level:id', unique across levels
 *   details  the level's own extra fields (see the builders below)
 *   parent   the node one level up (null for an event); an operation node
 *            reaches its job, manager and event through it
 *   children in run order (managers and jobs by position, operations by
 *            start time, as /logs returns them)
 */

export const LEVELS = {
  event: { label: 'Event', plural: 'Events', child: 'manager', depth: 0 },
  manager: { label: 'Manager', plural: 'Managers', child: 'job', depth: 1 },
  job: { label: 'Job', plural: 'Jobs', child: 'operation', depth: 2 },
  operation: { label: 'Operation', plural: 'Operations', child: null, depth: 3 },
};

export const LEVEL_ORDER = ['event', 'manager', 'job', 'operation'];

function makeNode(level, id, fields, parent) {
  return {
    key: `${level}:${id}`,
    level,
    id,
    name: fields.name,
    status: fields.status,
    startTime: fields.startTime ?? null,
    endTime: fields.endTime ?? null,
    errorMessage: fields.errorMessage ?? null,
    details: fields.details ?? {},
    parent,
    children: [],
  };
}

/**
 * Builds the node tree. Returns { events, byKey }: the event nodes (newest
 * first, as /logs orders them) and a key → node index used to re-find the
 * selection after a refresh.
 */
export function buildRunTree(rawEvents = []) {
  const byKey = new Map();
  const add = (node) => {
    byKey.set(node.key, node);
    return node;
  };

  const events = rawEvents.map((event) => {
    const eventNode = add(makeNode('event', event.event_id, {
      name: event.event_name,
      status: event.status,
      startTime: event.event_time,
      endTime: event.end_time,
      details: { source: event.source },
    }, null));

    eventNode.children = (event.managers ?? []).map((manager) => {
      const managerNode = add(makeNode('manager', manager.manager_id, {
        name: manager.manager_name,
        status: manager.status,
        startTime: manager.start_time,
        endTime: manager.end_time,
        errorMessage: manager.error_message,
        details: { cloudwatchUrl: manager.cloudwatch_url, requestId: manager.lambda_request_id },
      }, eventNode));

      managerNode.children = (manager.jobs ?? []).map((job) => {
        const jobNode = add(makeNode('job', job.job_id, {
          name: job.job_name,
          status: job.status,
          startTime: job.start_time,
          endTime: job.end_time,
          errorMessage: job.error_message,
          details: { datasourceId: job.datasource_id, params: job.params },
        }, managerNode));

        jobNode.children = (job.operations ?? []).map((operation) => add(makeNode('operation', operation.op_id, {
          name: operation.stage,
          status: operation.status,
          startTime: operation.start_time,
          endTime: operation.end_time,
          errorMessage: operation.error_message,
          details: { action: operation.action, recordCount: operation.record_count },
        }, jobNode)));

        return jobNode;
      });

      return managerNode;
    });

    return eventNode;
  });

  return { events, byKey };
}

/** Every node of one level across all events, newest first. */
export function flattenByLevel(eventNodes, level) {
  const depth = LEVELS[level].depth;
  let nodes = eventNodes;
  for (let i = 0; i < depth; i += 1) {
    nodes = nodes.flatMap((node) => node.children);
  }
  return [...nodes].sort((a, b) => timeValue(b.startTime) - timeValue(a.startTime));
}

/** [event, manager, job, operation], down to and including `node`. */
export function pathTo(node) {
  const path = [];
  for (let current = node; current; current = current.parent) path.unshift(current);
  return path;
}

/** e.g. '3 jobs · 1 failed', or '1,204 records' for an operation. */
export function summarize(node) {
  if (node.level === 'operation') {
    const count = node.details.recordCount;
    return count == null ? '' : `${count.toLocaleString()} records`;
  }
  const childLevel = LEVELS[node.level].child;
  const total = node.children.length;
  const noun = total === 1 ? LEVELS[childLevel].label.toLowerCase() : LEVELS[childLevel].plural.toLowerCase();
  const failed = node.children.filter((child) => child.status === 'Failed').length;
  return failed ? `${total} ${noun} · ${failed} failed` : `${total} ${noun}`;
}

function timeValue(value) {
  return value ? new Date(value).getTime() : 0;
}

export const formatTime = (value) => (value ? new Date(value).toLocaleString() : '—');

export function formatDuration(start, end) {
  if (!start || !end) return '';
  const seconds = Math.max(0, Math.round((new Date(end) - new Date(start)) / 1000));
  if (seconds >= 3600) return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
  return seconds >= 60 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s` : `${seconds}s`;
}
