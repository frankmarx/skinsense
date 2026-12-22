import React from 'react';
import { Link } from 'react-router-dom';
import { useAccount } from '../account/AccountProvider';
import { useAuth } from '../auth/AuthProvider';
import { PagesMenu } from './PagesMenu';
import { ProfileMenu } from './ProfileMenu';

const MENU_LINKS = [
  { to: '/account', label: 'View Account' },
  { to: '/settings', label: 'Settings' },
];
const ADMIN_MENU_LINKS = [...MENU_LINKS, { to: '/admin', label: 'Control Center' }];

/** Site header: the wordmark (home), the pages menu and the profile menu. Only admins get Control Center. */
export function Header() {
  const { user, signOut } = useAuth();
  const { account } = useAccount();
  return (
    <header className="site-header">
      <Link to="/home" className="brand">
        Skin<span className="brand-accent">sense</span>
      </Link>
      <div className="site-header__menus">
        <PagesMenu />
        <ProfileMenu
          links={user.isAdmin ? ADMIN_MENU_LINKS : MENU_LINKS}
          userName={account?.name ?? user.name ?? user.email}
          signOut={signOut}
        />
      </div>
    </header>
  );
}
