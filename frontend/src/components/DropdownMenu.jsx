import React, { useEffect, useId, useRef, useState } from 'react';

/**
 * A square icon button and the menu it opens. `children` are the menu's
 * contents (.menu-item links and buttons). Closes on a choice, a click
 * outside, Escape, or when keyboard focus leaves it.
 */
export function DropdownMenu({ label, icon, children }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const buttonRef = useRef(null);
  const menuId = useId();
  const close = () => setOpen(false);

  useEffect(() => {
    if (!open) return undefined;
    const onPointerDown = (event) => {
      if (!rootRef.current.contains(event.target)) setOpen(false);
    };
    const onKeyDown = (event) => {
      if (event.key !== 'Escape') return;
      setOpen(false);
      buttonRef.current.focus();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  // relatedTarget is null when focus goes nowhere (Safari does this when a
  // menu item is clicked), which must not close the menu before the click.
  const onBlur = ({ relatedTarget }) => {
    if (relatedTarget && !rootRef.current.contains(relatedTarget)) close();
  };

  const onMenuClick = (event) => {
    if (event.target.closest('.menu-item')) close();
  };

  return (
    <div className="dropdown" ref={rootRef} onBlur={onBlur}>
      <button
        type="button"
        ref={buttonRef}
        className={`btn btn-secondary btn-icon${open ? ' is-active' : ''}`}
        aria-label={label}
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen(!open)}
      >
        {icon}
      </button>
      {open && (
        <div className="menu" id={menuId} onClick={onMenuClick}>
          {children}
        </div>
      )}
    </div>
  );
}
