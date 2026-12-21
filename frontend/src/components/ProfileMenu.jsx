import React from 'react';
import { NavLink } from 'react-router-dom';
import { DropdownMenu } from './DropdownMenu';

// Line icon (24px grid, stroke = currentColor), so it follows the theme.
const UserIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21a8 8 0 0 1 16 0" />
  </svg>
);

/**
 * The person button in the header and its menu. `links` is a list of
 * { to, label }; Sign out and "Logged in as <userName>" follow them.
 */
export function ProfileMenu({ links, userName, signOut }) {
  return (
    <DropdownMenu label="Profile menu" icon={<UserIcon />}>
      {links.map((link) => (
        <NavLink key={link.to} to={link.to} className="menu-item">
          {link.label}
        </NavLink>
      ))}
      <button type="button" className="menu-item" onClick={signOut}>
        Sign out
      </button>
      <p className="menu-note">
        Logged in as <span className="menu-note-name">{userName}</span>
      </p>
    </DropdownMenu>
  );
}
