import React, { useEffect, useRef, useState } from 'react';
import { NavLink } from 'react-router-dom';

// Line icon (24px grid, stroke = currentColor), so it follows the theme.
const UserIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21a8 8 0 0 1 16 0" />
  </svg>
);

/**
 * The person button in the header and the menu it opens. `links` is a list of
 * { to, label }; Sign out and "Logged in as <userName>" follow them. Closes on
 * a choice, a click outside, Escape, or when keyboard focus leaves it.
 */
export function ProfileMenu({ links, userName, signOut }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const buttonRef = useRef(null);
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

  return (
    <div className="profile-menu" ref={rootRef} onBlur={onBlur}>
      <button
        type="button"
        ref={buttonRef}
        className={`btn btn-secondary btn-icon${open ? ' is-active' : ''}`}
        aria-label="Profile menu"
        aria-expanded={open}
        aria-controls="profile-menu"
        onClick={() => setOpen(!open)}
      >
        <UserIcon />
      </button>
      {open && (
        <div className="menu" id="profile-menu">
          {links.map((link) => (
            <NavLink key={link.to} to={link.to} className="menu-item" onClick={close}>
              {link.label}
            </NavLink>
          ))}
          <button type="button" className="menu-item" onClick={signOut}>
            Sign out
          </button>
          <p className="menu-note">
            Logged in as <span className="menu-note-name">{userName}</span>
          </p>
        </div>
      )}
    </div>
  );
}
