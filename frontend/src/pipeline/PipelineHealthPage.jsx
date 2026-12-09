import React, { useMemo, useState } from 'react';
import { RunExplorer } from './RunExplorer';
import { RunList } from './RunList';
import { buildRunTree, flattenByLevel } from './runModel';
import './pipeline.css';

/**
 * Pipeline health: a list of events, managers, jobs or operations; clicking
 * one opens the explorer (sidebar tree + nested rectangles) focused on it.
 * `events` is the GET /logs payload; AdminConsole fetches it and handles
 * auth errors.
 */
export function PipelineHealthPage({ events, error, onRefresh }) {
  const tree = useMemo(() => buildRunTree(events), [events]);
  const [level, setLevel] = useState('event');
  // The focused node's key, so the focus survives a refresh (which rebuilds
  // every node). null = list view.
  const [focusKey, setFocusKey] = useState(null);
  const focus = focusKey ? tree.byKey.get(focusKey) : null;

  if (error) {
    return <p role="alert" className="run-error-text">Couldn't load runs: {error}</p>;
  }

  if (focus) {
    return (
      <RunExplorer
        node={focus}
        onSelect={(node) => setFocusKey(node.key)}
        onExit={() => setFocusKey(null)}
        onRefresh={onRefresh}
      />
    );
  }

  return (
    <RunList
      level={level}
      onLevelChange={setLevel}
      nodes={flattenByLevel(tree.events, level)}
      onSelect={(node) => setFocusKey(node.key)}
      onRefresh={onRefresh}
    />
  );
}
