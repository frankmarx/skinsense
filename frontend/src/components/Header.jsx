import React from 'react';

// Line icons (24px grid, stroke = currentColor) so the header stays
// monochrome and follows the theme.
const Icon = ({ children }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {children}
  </svg>
);

const MoonIcon = () => (
  <Icon><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" /></Icon>
);

const SunIcon = () => (
  <Icon>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
  </Icon>
);

const SlidersIcon = () => (
  <Icon>
    <path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12" />
    <circle cx="16" cy="6" r="2" />
    <circle cx="10" cy="12" r="2" />
    <circle cx="18" cy="18" r="2" />
  </Icon>
);

export const Header = ({ theme, toggleTheme, showAdmin, setShowAdmin, showAdminToggle, userLabel, signOut }) => (
  <header className="site-header">
    <span className="brand">
      Skin<span className="brand-accent">sense</span>
    </span>
    <div className="header-actions">
      {userLabel && <span className="header-user">{userLabel}</span>}
      <button
        type="button"
        onClick={toggleTheme}
        className="btn btn-secondary btn-icon"
        aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
        title={theme === 'light' ? 'Dark mode' : 'Light mode'}
      >
        {theme === 'light' ? <MoonIcon /> : <SunIcon />}
      </button>
      {showAdminToggle && (
        <button
          type="button"
          onClick={() => setShowAdmin((prev) => !prev)}
          className="btn btn-secondary btn-icon"
          aria-label="Admin panel"
          aria-pressed={Boolean(showAdmin)}
          title="Admin panel"
        >
          <SlidersIcon />
        </button>
      )}
      <button type="button" onClick={signOut} className="btn btn-secondary">
        Sign out
      </button>
    </div>
  </header>
);
