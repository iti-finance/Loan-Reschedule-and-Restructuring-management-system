import {
  Avatar, Badge, Box, ButtonBase, Chip, Divider, Drawer, IconButton, List, ListItemButton, ListItemIcon, ListItemText, Menu,
  MenuItem, Paper, Tooltip, Typography, useMediaQuery,
} from '@mui/material';
import DarkIcon from '@mui/icons-material/DarkModeOutlined';
import LightIcon from '@mui/icons-material/LightModeOutlined';
import DashboardIcon from '@mui/icons-material/SpaceDashboardOutlined';
import LoansIcon from '@mui/icons-material/LocalShippingOutlined';
import UploadIcon from '@mui/icons-material/CloudUploadOutlined';
import ProposalIcon from '@mui/icons-material/AssignmentTurnedInOutlined';
import BulkIcon from '@mui/icons-material/DynamicFeedOutlined';
import SchemeIcon from '@mui/icons-material/TuneOutlined';
import UsersIcon from '@mui/icons-material/PeopleAltOutlined';
import ReportIcon from '@mui/icons-material/AssessmentOutlined';
import ScheduleIcon from '@mui/icons-material/EventNoteOutlined';
import AuditIcon from '@mui/icons-material/ManageHistoryOutlined';
import SettingsIcon from '@mui/icons-material/SettingsOutlined';
import CollapseIcon from '@mui/icons-material/ChevronLeft';
import MenuIcon from '@mui/icons-material/Menu';
import { alpha, useTheme } from '@mui/material/styles';
import { ReactNode, useEffect, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { PRINT_WIDTH, useColorMode } from '../ColorMode';
import ErrorBoundary from './ErrorBoundary';
import { branchesLabel } from '../utils/branches';

const WIDTH = 212;  // fits "Proposals & Approvals"; with a pending-count badge the label is shortened with "…"
const RAIL = 68;
const GAP = 12;     // the panel floats this far from the window edges
const COLLAPSED_KEY = 'lrrms.sidebarCollapsed';

/* Collapse / expand motion. The panel narrows or widens and clips its contents; icons, the avatar and the buttons
 * keep their positions in both states, and only text fades: out quickly as the panel narrows, in once it has
 * mostly opened. Nothing is added or removed mid-animation, so nothing jumps. */
const DUR = 220;
const EASE = 'cubic-bezier(0.4, 0, 0.2, 1)';
const STILL = { '@media (prefers-reduced-motion: reduce)': { transition: 'none !important' } };
const ease = (...props: string[]) => props.map((p) => `${p} ${DUR}ms ${EASE}`).join(', ');
const fadeTransition = (hidden: boolean) => (hidden ? 'opacity 110ms ease-out' : 'opacity 160ms ease-in 100ms');
const fade = (hidden: boolean) => ({ opacity: hidden ? 0 : 1, transition: fadeTransition(hidden), ...STILL });
// Row geometry: the rail is RAIL px wide; items sit 7px in, so a 20px icon 16px further in is centred on the rail.
const ICON_PAD = '16px';
type NavItem = { to: string; label: string; icon: ReactNode; perm: string };
const NAV: { section: string; items: NavItem[] }[] = [
  {
    section: 'Operations', items: [
      { to: '/', label: 'Dashboard', icon: <DashboardIcon />, perm: 'dashboard:view' },
      { to: '/loans', label: 'Loan Accounts', icon: <LoansIcon />, perm: 'loan:read' },
      { to: '/simulations', label: 'Proposals & Approvals', icon: <ProposalIcon />, perm: 'simulation:read' },
    ],
  },
  {
    section: 'Batch & analytics', items: [
      { to: '/bulk-simulations', label: 'Bulk Simulation', icon: <BulkIcon />, perm: 'simulation:bulk' },
      { to: '/repayment-schedules', label: 'Repayment schedules', icon: <ScheduleIcon />, perm: 'simulation:read' },
      { to: '/reports', label: 'Reports & MIS', icon: <ReportIcon />, perm: 'report:view' },
      { to: '/uploads', label: 'Bulk Upload', icon: <UploadIcon />, perm: 'loan:upload' },
    ],
  },
  {
    section: 'Administration', items: [
      { to: '/schemes', label: 'Scheme Configuration', icon: <SchemeIcon />, perm: 'scheme:manage' },
      { to: '/users', label: 'Users', icon: <UsersIcon />, perm: 'user:manage' },
      { to: '/audit', label: 'Audit Trail', icon: <AuditIcon />, perm: 'audit:view' },
    ],
  },
];

const initials = (name?: string) =>
  (name ?? '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('') || '?';

/** Pending counts shown as menu badges: the user's review queue and, for account managers, access requests. */
function useBadges() {
  const { can } = useAuth();
  const loc = useLocation();
  // Proposals waiting for this user: the checker queue (submitted / under review, made by someone else), or for
  // approvers without check rights, the approval queue. Same queues and counts as the Proposals page tabs.
  const queue = can('workflow:check') ? 'checker' : can('workflow:approve') ? 'approver' : null;
  const [pending, setPending] = useState<number | null>(null);
  useEffect(() => {
    if (!queue) return;
    api.get<{ total: number }>('/simulations', { params: { page: 1, page_size: 1, queue } })
      .then((r) => setPending(r.data.total)).catch(() => setPending(null));
  }, [queue, loc.pathname]);  // refreshed on every page change, e.g. after acting on a proposal
  // Access requests from the sign-in page, for users who manage accounts. The Users page signals a change
  // (approve / reject) with the 'lrrms:access-requests' event, so the badge updates without a page change.
  const manager = can('user:manage');
  const [requests, setRequests] = useState(0);
  useEffect(() => {
    if (!manager) return;
    const fetchCount = () => api.get<{ pending: number }>('/access-requests/count')
      .then((r) => setRequests(r.data.pending)).catch(() => setRequests(0));
    fetchCount();
    window.addEventListener('lrrms:access-requests', fetchCount);
    return () => window.removeEventListener('lrrms:access-requests', fetchCount);
  }, [manager, loc.pathname]);

  const count = (to: string) => (to === '/simulations' && pending ? pending : to === '/users' ? requests : 0);
  const help = (to: string) => (to === '/users'
    ? `${requests.toLocaleString('en-IN')} access request${requests === 1 ? '' : 's'} to review`
    : `${pending?.toLocaleString('en-IN')} awaiting your ${queue === 'checker' ? 'review' : 'approval'}`);
  return { count, help };
}

/** What the floating panel holds: brand, the menu, and the signed-in user with the display controls. */
function PanelContent({ collapsed, onToggle, onNavigate }: {
  /** Always false on small screens, where the panel is a slide-in drawer. */
  collapsed: boolean;
  /** Absent on small screens, where the panel never collapses. */
  onToggle?: () => void;
  onNavigate?: () => void;
}) {
  const { user, can, logout } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const { mode, choice, setChoice } = useColorMode();
  const { count: badge, help: badgeHelpOf } = useBadges();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const go = (to: string) => { nav(to); onNavigate?.(); };
  const who = `${user?.role.name ?? ''}${user?.branch ? ` · ${branchesLabel(user)}` : ''}`;

  // 26px buttons: two side by side fit the rail, so the row never re-flows into a column
  const themeButton = (
    <Tooltip title={mode === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'} placement={collapsed ? 'right' : 'top'}>
      <IconButton size="small" onClick={() => setChoice(mode === 'dark' ? 'light' : 'dark')} aria-label="Toggle dark mode"
        sx={{ color: 'text.secondary', p: '3px' }}>
        {mode === 'dark' ? <LightIcon fontSize="small" /> : <DarkIcon fontSize="small" />}
      </IconButton>
    </Tooltip>
  );
  // Settings sits with the panel's own controls rather than in the menu list; same permission as before
  const onSettings = loc.pathname.startsWith('/settings');
  const settingsButton = can('user:manage') && (
    <Tooltip title="Settings" placement={collapsed ? 'right' : 'top'}>
      <IconButton size="small" onClick={() => go('/settings')} aria-label="Settings" aria-current={onSettings ? 'page' : undefined}
        sx={(t) => ({
          p: '3px', color: onSettings ? 'primary.main' : 'text.secondary',
          bgcolor: onSettings ? alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.24 : 0.1) : undefined,
        })}>
        <SettingsIcon fontSize="small" />
      </IconButton>
    </Tooltip>
  );
  const collapseButton = onToggle && (
    <Tooltip title={collapsed ? 'Expand menu' : 'Collapse menu'} placement={collapsed ? 'right' : 'top'}>
      <IconButton size="small" onClick={onToggle} aria-label={collapsed ? 'Expand menu' : 'Collapse menu'} aria-expanded={!collapsed}
        sx={{ color: 'text.secondary', p: '3px' }}>
        <CollapseIcon fontSize="small" sx={{ transform: collapsed ? 'rotate(180deg)' : 'none', transition: ease('transform'), ...STILL }} />
      </IconButton>
    </Tooltip>
  );
  // Open: spread across the panel (theme left, settings centre, collapse right). Rail: too narrow for three, so
  // they glide into a column centred on the rail.
  const controls = [themeButton, settingsButton, collapseButton].filter(Boolean);
  const BTN = 26;
  const centre = `calc(50% - ${BTN / 2}px)`;
  const openLeft = (i: number) => (i === 0 ? '4px' : i === controls.length - 1 ? `calc(100% - ${BTN + 4}px)` : centre);
  return (
    <>
      {/* Brand: the full logo when open, the ITI mark on the rail, cross-faded in the same spot. The subtitle keeps
          its height on the rail too, so the menu below never moves up or down. */}
      <Box sx={{ px: 1, pt: 2, pb: 1.25 }}>
        <ButtonBase onClick={() => go('/')} aria-label="LRMS home" sx={{ position: 'relative', display: 'block', width: '100%', height: 30, borderRadius: 1 }}>
          <Box component="img" src={`${import.meta.env.BASE_URL}ITI%20Logo.png`} alt="" aria-hidden
            sx={{ position: 'absolute', top: 0, left: 0, width: RAIL - 16, height: 30, objectFit: 'contain', ...fade(!collapsed) }} />
          <Box component="img" src={`${import.meta.env.BASE_URL}ITI%20Finance%20Logo.png`} alt="ITI Finance"
            sx={{ position: 'absolute', top: 2, left: 7, height: 26, width: 'auto', maxWidth: 'none', ...fade(collapsed) }} />
        </ButtonBase>
        <Typography noWrap title="Loan Restructuring Management System" aria-hidden={collapsed}
          sx={{ mt: 1, px: 1, fontSize: 11.5, color: 'text.secondary', lineHeight: 1.3, ...fade(collapsed) }}>
          <Box component="span" sx={{ fontWeight: 700, color: 'text.primary', letterSpacing: 0.5 }}>LRMS</Box>
          {' · '}Loan Restructuring
        </Typography>
      </Box>
      <Divider sx={{ mx: 1.5 }} />

      {/* Scrolls only on short windows, with a thin scrollbar that shows while the pointer is over the menu. */}
      <Box component="nav" aria-label="Main" sx={(t) => {
        const thumb = alpha(t.palette.text.primary, 0.22);
        return {
          flexGrow: 1, overflowY: 'auto', overflowX: 'hidden', py: 0.75,
          scrollbarWidth: 'thin', scrollbarColor: 'transparent transparent',
          '&:hover, &:focus-within': { scrollbarColor: `${thumb} transparent` },
          '&::-webkit-scrollbar': { width: 6 },
          '&::-webkit-scrollbar-thumb': { borderRadius: 3, background: 'transparent' },
          '&:hover::-webkit-scrollbar-thumb, &:focus-within::-webkit-scrollbar-thumb': { background: thumb },
        };
      }}>
        {NAV.map(({ section, items }, si) => {
          const visible = items.filter((n) => can(n.perm));
          if (!visible.length) return null;
          return (
            <Box key={section} sx={{ mt: si ? 0.75 : 0 }}>
              {/* open: the section heading; on the rail it folds away and a thin divider fades in */}
              {si > 0 && (
                <Divider sx={{ mx: 2, my: collapsed ? 0.75 : 0, opacity: collapsed ? 1 : 0,
                  transition: `${ease('margin')}, ${fadeTransition(!collapsed)}`, ...STILL }} />
              )}
              <Typography component="div" aria-hidden={collapsed} sx={{
                px: 2.25, pt: collapsed ? 0 : 0.75, pb: collapsed ? 0 : 0.25, maxHeight: collapsed ? 0 : 28, overflow: 'hidden', whiteSpace: 'nowrap',
                fontSize: 10.5, fontWeight: 600, letterSpacing: 0.8, textTransform: 'uppercase', color: 'text.secondary',
                opacity: collapsed ? 0 : 1, transition: `${ease('max-height', 'padding')}, ${fadeTransition(collapsed)}`, ...STILL,
              }}>{section}</Typography>
              <List dense disablePadding>
                {visible.map((n) => {
                  const active = n.to === '/' ? loc.pathname === '/' : loc.pathname.startsWith(n.to);
                  const count = badge(n.to);
                  return (
                    <Tooltip key={n.to} placement="right" disableHoverListener={!collapsed}
                      title={collapsed ? `${n.label}${count ? ` · ${badgeHelpOf(n.to)}` : ''}` : ''}>
                      <ListItemButton selected={active} onClick={() => go(n.to)} aria-current={active ? 'page' : undefined}
                        sx={(t) => ({
                          mx: 1, my: 0.125, borderRadius: 1.5, py: 0.45, pl: ICON_PAD, pr: 1, overflow: 'hidden', whiteSpace: 'nowrap',
                          '&.Mui-selected': {
                            bgcolor: alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.24 : 0.1),
                            color: t.palette.mode === 'dark' ? t.palette.primary.light : t.palette.primary.main,
                            // a short teal bar on the inside edge marks the current page
                            boxShadow: `inset 3px 0 0 ${t.palette.primary.main}`,
                            '& .MuiListItemIcon-root': { color: 'inherit' },
                            '& .MuiListItemText-primary': { fontWeight: 600 },
                            '&:hover': { bgcolor: alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.3 : 0.14) },
                          },
                        })}>
                        <ListItemIcon sx={{ minWidth: 20, width: 20, mr: '10px', flexShrink: 0, justifyContent: 'center', '& .MuiSvgIcon-root': { fontSize: 20 } }}>
                          {/* the pending count becomes a dot on the rail; the badge scales in and out by itself */}
                          <Badge color="warning" variant="dot" overlap="circular" invisible={!(collapsed && count)}>{n.icon}</Badge>
                        </ListItemIcon>
                        <ListItemText primary={n.label} primaryTypographyProps={{ noWrap: true, fontSize: 13.5 }}
                          sx={{ my: 0, minWidth: 0, ...fade(collapsed) }} />
                        {count > 0 && (
                          <Tooltip title={badgeHelpOf(n.to)}>
                            <Chip size="small" color="warning" label={count.toLocaleString('en-IN')} aria-hidden={collapsed}
                              sx={{ height: 20, fontSize: 11, fontWeight: 600, ml: 0.5, flexShrink: 0, '& .MuiChip-label': { px: 0.75 },
                                pointerEvents: collapsed ? 'none' : undefined, ...fade(collapsed) }} />
                          </Tooltip>
                        )}
                      </ListItemButton>
                    </Tooltip>
                  );
                })}
              </List>
            </Box>
          );
        })}
      </Box>

      {/* The signed-in user (opens the account menu), then the display controls. */}
      <Divider sx={{ mx: 1.5 }} />
      <Box sx={{ px: 1, py: 1.25 }}>
        <Tooltip title={collapsed ? `${user?.full_name ?? ''} · ${who}` : ''} placement="right">
          <ButtonBase onClick={(e) => setAnchor(e.currentTarget)} aria-label="Account menu" aria-haspopup="menu"
            sx={{
              width: '100%', borderRadius: 1.5, py: 0.75, px: '9px', gap: 1.25, justifyContent: 'flex-start', textAlign: 'left',
              overflow: 'hidden', '&:hover': { bgcolor: 'action.hover' },
            }}>
            <Avatar sx={{ width: 34, height: 34, flexShrink: 0, fontSize: 13.5, fontWeight: 600, bgcolor: 'primary.main', color: 'primary.contrastText' }}>
              {initials(user?.full_name)}
            </Avatar>
            <Box sx={{ minWidth: 0, ...fade(collapsed) }} aria-hidden={collapsed}>
              <Typography noWrap sx={{ fontSize: 13.5, fontWeight: 600, lineHeight: 1.3 }}>{user?.full_name}</Typography>
              <Typography noWrap sx={{ fontSize: 11.5, color: 'text.secondary', lineHeight: 1.3 }}>{who}</Typography>
            </Box>
          </ButtonBase>
        </Tooltip>
        <Menu anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}
          anchorOrigin={{ vertical: 'top', horizontal: collapsed ? 'right' : 'left' }}
          transformOrigin={{ vertical: 'bottom', horizontal: 'left' }}>
          <MenuItem onClick={() => { setAnchor(null); go('/change-password'); }}>Change password</MenuItem>
          {choice !== 'system' && (
            <MenuItem onClick={() => { setAnchor(null); setChoice('system'); }}>Use system light/dark setting</MenuItem>
          )}
          <MenuItem onClick={async () => { setAnchor(null); await logout(); nav('/login'); }}>Sign out</MenuItem>
        </Menu>
        <Box sx={{ position: 'relative', mt: 0.75, width: '100%', height: collapsed ? BTN * controls.length : BTN,
          transition: ease('height'), ...STILL }}>
          {controls.map((c, i) => (
            <Box key={i} sx={{
              position: 'absolute', display: 'flex', left: collapsed ? centre : openLeft(i), top: collapsed ? i * BTN : 0,
              transition: ease('left', 'top'), ...STILL,
            }}>{c}</Box>
          ))}
        </Box>
      </Box>
    </>
  );
}

/** The panel's card look, shared by the docked panel and the small-screen drawer. */
const panelSx = {
  display: 'flex', flexDirection: 'column', overflow: 'hidden', borderRadius: 3, border: 1, borderColor: 'divider',
  bgcolor: 'background.paper',
  boxShadow: (t: { palette: { mode: string } }) => (t.palette.mode === 'dark'
    ? '0 8px 28px rgba(0,0,0,0.45)' : '0 8px 28px rgba(35,78,75,0.10), 0 1px 3px rgba(35,78,75,0.08)'),
} as const;

export default function Layout() {
  const loc = useLocation();
  const theme = useTheme();
  const wide = useMediaQuery(theme.breakpoints.up('md'));
  const { printing } = useColorMode();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSED_KEY) === '1');
  const [mobileOpen, setMobileOpen] = useState(false);
  const toggle = () => setCollapsed((c) => { localStorage.setItem(COLLAPSED_KEY, c ? '0' : '1'); return !c; });
  const width = collapsed ? RAIL : WIDTH;

  useEffect(() => setMobileOpen(false), [loc.pathname]);

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh' }}>
      {wide ? (
        <>
          {/* Holds the panel's place in the row; the panel itself is fixed and floats GAP px from the edges. */}
          <Box className="no-print" sx={{ width: width + GAP, flexShrink: 0, transition: ease('width'), ...STILL }} />
          <Paper component="aside" className="no-print" elevation={0} sx={{
            ...panelSx, position: 'fixed', top: GAP, bottom: GAP, left: GAP, width, zIndex: theme.zIndex.drawer,
            transition: ease('width'), ...STILL,
          }}>
            <PanelContent collapsed={collapsed} onToggle={toggle} />
          </Paper>
        </>
      ) : (
        <>
          <Paper className="no-print" elevation={0} sx={{
            ...panelSx, position: 'fixed', top: GAP, left: GAP, zIndex: theme.zIndex.appBar, borderRadius: 2,
          }}>
            <IconButton onClick={() => setMobileOpen(true)} aria-label="Open menu"><MenuIcon /></IconButton>
          </Paper>
          <Drawer variant="temporary" open={mobileOpen} onClose={() => setMobileOpen(false)} className="no-print"
            ModalProps={{ keepMounted: true }}
            PaperProps={{ sx: { ...panelSx, width: WIDTH, m: `${GAP}px`, height: `calc(100% - ${GAP * 2}px)` } }}>
            <PanelContent collapsed={false} onNavigate={() => setMobileOpen(false)} />
          </Drawer>
        </>
      )}
      <Box component="main" sx={{
        flexGrow: 1, minWidth: 0, p: 3, pt: { xs: 9, md: 3 }, maxWidth: printing ? PRINT_WIDTH : undefined, '@media print': { p: 0 },
      }}>
        {/* a page that fails to draw shows an error here; the menu stays usable. New path = fresh start. */}
        <ErrorBoundary key={loc.pathname}><Outlet /></ErrorBoundary>
      </Box>
    </Box>
  );
}
