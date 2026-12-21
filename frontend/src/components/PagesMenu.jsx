import React from 'react';
import { NavLink } from 'react-router-dom';
import { DropdownMenu } from './DropdownMenu';

const PAGES = [
  { to: '/home', label: 'Home' },
  { to: '/inventory', label: 'Inventory' },
  { to: '/views', label: 'Views' },
];

const HamburgerIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" aria-hidden="true">
    <path d="M4 6h16M4 12h16M4 18h16" />
  </svg>
);

/** The hamburger button in the header and its menu of the app's main pages. */
export function PagesMenu() {
  return (
    <DropdownMenu label="Pages menu" icon={<HamburgerIcon />}>
      {PAGES.map((page) => (
        <NavLink key={page.to} to={page.to} className="menu-item">
          {page.label}
        </NavLink>
      ))}
    </DropdownMenu>
  );
}
