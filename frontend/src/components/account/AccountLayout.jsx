import React from 'react';
import { Link } from 'react-router-dom';
import './account.css';

/**
 * Page frame for /sign-in, /sign-up, /forgot-password, /account and
 * /settings: the
 * wordmark (signed-out pages, which have no site header), one narrow column
 * and the page heading. Without a `title`, the eyebrow is the heading.
 */
export function AccountLayout({ eyebrow, title, lede, showBrand = true, wide = false, children }) {
  const Eyebrow = title ? 'span' : 'h1';
  return (
    <main className={`account-page${wide ? ' account-page--wide' : ''}`}>
      {showBrand && (
        <Link to="/" className="brand account-brand">
          Skin<span className="brand-accent">sense</span>
        </Link>
      )}
      <Eyebrow className="eyebrow">{eyebrow}</Eyebrow>
      {title && <h1 className="account-title">{title}</h1>}
      {lede && <p className="muted account-lede">{lede}</p>}
      {children}
    </main>
  );
}
