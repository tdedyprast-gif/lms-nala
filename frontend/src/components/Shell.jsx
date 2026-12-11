import React, { useState, useEffect } from 'react';
import { NavLink, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../lib/auth';
import { ROLE_LABEL } from '../lib/constants';
import {
  LayoutDashboard, GraduationCap, BookOpen, ClipboardCheck,
  Users, Target, LogOut, HeartHandshake, BarChart3,
  Menu, X, HardDrive
} from 'lucide-react';

const NAV = {
  admin: [
    { to: '/dashboard', icon: LayoutDashboard, label: 'Dashboard' },
    { to: '/programs', icon: Target, label: 'Program & Donor' },
    { to: '/courses', icon: BookOpen, label: 'Course' },
    { to: '/users', icon: Users, label: 'Pengguna' },
    { to: '/backup', icon: HardDrive, label: 'Backup & Restore' },
  ],
  donor: [
    { to: '/dashboard', icon: LayoutDashboard, label: 'Dashboard' },
    { to: '/programs', icon: HeartHandshake, label: 'Program Saya' },
  ],
  instructor: [
    { to: '/dashboard', icon: LayoutDashboard, label: 'Dashboard' },
    { to: '/courses', icon: BookOpen, label: 'Course Saya' },
    { to: '/grading', icon: ClipboardCheck, label: 'Penilaian' },
    { to: '/cohort', icon: BarChart3, label: 'Cohort' },
  ],
  student: [
    { to: '/dashboard', icon: LayoutDashboard, label: 'Dashboard' },
    { to: '/browse', icon: BookOpen, label: 'Katalog Course' },
    { to: '/my-courses', icon: GraduationCap, label: 'Kursus Saya' },
  ],
};

function SidebarContent({ items, user, onNavigate, onLogout, showClose, onClose }) {
  return (
    <>
      <div className="mb-8 flex items-start justify-between gap-2">
        <div>
          <p className="label text-[#4F6F52]">Circlo</p>
          <h1 className="text-xl font-bold mt-1">EmpowerLearn</h1>
        </div>
        {showClose && (
          <button
            type="button"
            onClick={onClose}
            data-testid="mobile-menu-close"
            aria-label="Tutup menu"
            className="p-2 -mr-2 rounded-md text-[#666] hover:text-[#1A1A1A] hover:bg-[#F5F5F0]"
          >
            <X size={20} />
          </button>
        )}
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto">
        {items.map((it) => {
          const Icon = it.icon;
          return (
            <NavLink
              key={it.to}
              to={it.to}
              onClick={onNavigate}
              data-testid={`nav-${it.to.replace('/', '') || 'dashboard'}`}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-md text-sm font-medium transition-colors duration-200 ${
                  isActive ? 'bg-[#E9F1EC] text-[#1A4D2E]' : 'text-[#1A1A1A] hover:bg-[#F5F5F0]'
                }`
              }
            >
              <Icon size={18} strokeWidth={2} />
              {it.label}
            </NavLink>
          );
        })}
      </nav>

      <div className="pt-6 border-t border-[#E5E5E0]">
        <div className="mb-3">
          <p className="text-sm font-semibold truncate">{user?.name}</p>
          <p className="text-xs text-[#666] truncate">{user?.email}</p>
          <span className="chip chip-primary mt-2 inline-flex">{ROLE_LABEL[user?.role]}</span>
        </div>
        <button
          data-testid="logout-btn"
          onClick={onLogout}
          className="btn btn-outline w-full flex items-center justify-center gap-2 text-sm"
        >
          <LogOut size={16} /> Keluar
        </button>
      </div>
    </>
  );
}

export default function Shell({ children }) {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const items = NAV[user?.role] || [];

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!mobileOpen) return undefined;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setMobileOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [mobileOpen]);

  const handleLogout = () => {
    setMobileOpen(false);
    logout();
    nav('/login');
  };

  return (
    <div className="min-h-screen flex bg-[#F5F5F0]">
      <aside
        className="hidden md:flex md:flex-col w-64 shrink-0 border-r border-[#E5E5E0] bg-white p-6"
        data-testid="sidebar"
      >
        <SidebarContent items={items} user={user} onLogout={handleLogout} />
      </aside>

      {/* Mobile Off-canvas Drawer */}
      <div className="md:hidden">
        <div
          onClick={() => setMobileOpen(false)}
          aria-hidden="true"
          className={`fixed inset-0 z-40 bg-black/40 transition-opacity duration-200 ${
            mobileOpen ? 'opacity-100 pointer-events-auto' : 'opacity-0 pointer-events-none'
          }`}
        />
        <aside
          data-testid="mobile-sidebar"
          aria-hidden={!mobileOpen}
          className={`fixed inset-y-0 left-0 z-50 w-72 max-w-[82vw] bg-white border-r border-[#E5E5E0] p-6 flex flex-col shadow-xl transform transition-transform duration-200 ease-out ${
            mobileOpen ? 'translate-x-0' : '-translate-x-full'
          }`}
        >
          <SidebarContent
            items={items}
            user={user}
            onNavigate={() => setMobileOpen(false)}
            onLogout={handleLogout}
            showClose
            onClose={() => setMobileOpen(false)}
          />
        </aside>
      </div>

      <main className="flex-1 min-w-0 overflow-y-auto">
        <div className="md:hidden sticky top-0 z-30 flex items-center justify-between px-4 py-3 bg-white border-b border-[#E5E5E0]">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              data-testid="mobile-menu-btn"
              aria-label="Buka menu navigasi"
              aria-expanded={mobileOpen}
              className="p-2 -ml-2 rounded-md text-[#1A1A1A] hover:bg-[#F5F5F0]"
            >
              <Menu size={22} />
            </button>
            <h1 className="font-bold truncate">EmpowerLearn</h1>
          </div>
          {user?.role && (
            <span className="chip chip-primary shrink-0">{ROLE_LABEL[user.role]}</span>
          )}
        </div>
        <div className="p-4 sm:p-6 md:p-10">{children}</div>
      </main>
    </div>
  );
}
