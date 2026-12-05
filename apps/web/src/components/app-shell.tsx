"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ComponentType } from "react";
import {
  Bell,
  Bot,
  Boxes,
  Building2,
  CheckSquare,
  ChevronDown,
  ClipboardList,
  Factory,
  FileSpreadsheet,
  FileText,
  FlaskConical,
  History,
  LayoutDashboard,
  Menu,
  Package,
  Package2,
  PanelLeftClose,
  PanelLeftOpen,
  Receipt,
  Settings,
  ShoppingCart,
  Sparkles,
  Truck,
  Users,
} from "lucide-react";
import type { NavItem } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import { LogoutButton } from "./logout-button";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "./ui/collapsible";
import { ScrollArea } from "./ui/scroll-area";
import { Separator } from "./ui/separator";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "./ui/sheet";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "./ui/tooltip";

type IconComponent = ComponentType<{ className?: string }>;

const ICON_MAP: Record<string, IconComponent> = {
  "/": LayoutDashboard,
  "/assistant": Bot,
  "/notifications": Bell,
  "/inventory": Boxes,
  "/raw-materials": FlaskConical,
  "/products": Package,
  "/production-orders": Factory,
  "/purchase-requests": ClipboardList,
  "/approvals": CheckSquare,
  "/purchase-orders": ShoppingCart,
  "/vendors": Truck,
  "/sales-orders": FileSpreadsheet,
  "/customers": Building2,
  "/receivables": Receipt,
  "/employees": Users,
  "/audit": History,
  "/documents": FileText,
  "/admin": Settings,
};

const STORAGE_KEY = "pp_erp_sidebar_collapsed";

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "U";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

function isRouteActive(href: string, pathname: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

function breadcrumbFor(pathname: string, items: NavItem[]): { section: string; label: string } {
  const exact = items.find((i) => i.href === pathname);
  if (exact) return { section: exact.section || "Workspace", label: exact.label };
  const prefix = items
    .filter((i) => i.href !== "/" && pathname.startsWith(`${i.href}/`))
    .sort((a, b) => b.href.length - a.href.length)[0];
  if (prefix) return { section: prefix.section || "Workspace", label: prefix.label };
  return { section: "Workspace", label: "Overview" };
}

type ShellUser = {
  fullName: string;
  roleLabel: string;
  employeeId: string;
  departmentCode: string;
  canUseAssistant: boolean;
};

type Props = {
  items: NavItem[];
  user: ShellUser;
  children: React.ReactNode;
};

export function AppShell({ items, user, children }: Props) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [openSections, setOpenSections] = useState<Record<string, boolean>>({
    "Later milestones": false,
  });

  // Restore saved desktop sidebar preference after hydration (default expanded).
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved === "1") {
        // eslint-disable-next-line react-hooks/set-state-in-effect
        setCollapsed(true);
      }
    } catch {
      /* storage unavailable */
    }
  }, []);

  // Keyboard shortcut: Ctrl+B / Cmd+B toggles the desktop sidebar.
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
        e.preventDefault();
        setCollapsed((prev) => {
          const next = !prev;
          try {
            window.localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
          } catch {
            /* ignore */
          }
          return next;
        });
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
      } catch {
        /* ignore */
      }
      return next;
    });
  }

  function isSectionOpen(section: string): boolean {
    return openSections[section] ?? true;
  }

  function toggleSection(section: string, next: boolean) {
    setOpenSections((prev) => ({ ...prev, [section]: next }));
  }

  const sections = [...new Set(items.map((i) => i.section))];
  const crumb = breadcrumbFor(pathname, items);
  const isAssistantRoute = pathname === "/assistant";

  function renderNavList(isCompact: boolean, onNavigate?: () => void) {
    return (
      <nav aria-label="Main" className={cn("flex flex-col gap-3", isCompact ? "px-2 py-3" : "p-3")}>
        {sections.map((section) => {
          const groupItems = items.filter((i) => i.section === section);
          if (groupItems.length === 0) return null;

          // Top workspace items (no collapsible header)
          if (!section) {
            return (
              <div key="workspace" className="flex flex-col gap-0.5">
                {!isCompact ? (
                  <p className="px-2.5 pb-1 pt-0.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground/80">
                    Workspace
                  </p>
                ) : null}
                {groupItems.map((item) => (
                  <SidebarNavItem
                    key={item.href}
                    item={item}
                    active={isRouteActive(item.href, pathname)}
                    compact={isCompact}
                    onNavigate={onNavigate}
                  />
                ))}
              </div>
            );
          }

          // In compact icon-rail mode, separate groups cleanly with a thin divider
          if (isCompact) {
            return (
              <div key={section} className="flex flex-col gap-0.5">
                <Separator className="my-1 bg-sidebar-border/80" />
                {groupItems.map((item) => (
                  <SidebarNavItem
                    key={item.href}
                    item={item}
                    active={isRouteActive(item.href, pathname)}
                    compact
                    onNavigate={onNavigate}
                  />
                ))}
              </div>
            );
          }

          const open = isSectionOpen(section);
          return (
            <Collapsible
              key={section}
              open={open}
              onOpenChange={(v) => toggleSection(section, v)}
              className="flex flex-col gap-0.5"
            >
              <CollapsibleTrigger className="group flex w-full cursor-pointer items-center justify-between rounded-md px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground/80 transition-colors hover:bg-muted-bg/70 hover:text-foreground">
                <span>{section}</span>
                <ChevronDown
                  className={cn(
                    "size-3.5 text-muted-foreground transition-transform duration-150",
                    open ? "rotate-0" : "-rotate-90",
                  )}
                />
              </CollapsibleTrigger>
              <CollapsibleContent className="flex flex-col gap-0.5 pt-0.5">
                {groupItems.map((item) => (
                  <SidebarNavItem
                    key={item.href}
                    item={item}
                    active={isRouteActive(item.href, pathname)}
                    compact={false}
                    onNavigate={onNavigate}
                  />
                ))}
              </CollapsibleContent>
            </Collapsible>
          );
        })}
      </nav>
    );
  }

  return (
    <TooltipProvider delayDuration={120}>
      <div
        className={cn(
          "flex bg-background",
          isAssistantRoute ? "h-svh overflow-hidden" : "min-h-svh",
        )}
      >
        {/* Desktop Fixed / Sticky Collapsible Sidebar (never scrolls away with main content) */}
        <aside
          data-testid="app-sidebar"
          data-collapsed={collapsed ? "true" : "false"}
          className={cn(
            "sticky top-0 hidden h-svh shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200 ease-out md:flex",
            collapsed ? "w-16" : "w-64",
          )}
        >
          {/* Brand Header */}
          <div
            className={cn(
              "flex h-14 shrink-0 items-center border-b border-sidebar-border",
              collapsed ? "justify-center px-2" : "gap-2.5 px-4",
            )}
          >
            <Link
              href="/"
              className={cn(
                "flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-md",
                collapsed && "justify-center",
              )}
              title="Poly Packaging ERP"
            >
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-brand text-white shadow-xs">
                <Package2 className="size-4.5" />
              </span>
              {!collapsed ? (
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold leading-tight tracking-tight text-foreground">
                    Poly Packaging
                  </p>
                  <p className="truncate text-[11px] font-medium text-muted-foreground">
                    ERP &amp; AI Workspace
                  </p>
                </div>
              ) : null}
            </Link>
          </div>

          {/* Independent scrollable navigation region */}
          <ScrollArea className="flex-1 min-h-0">{renderNavList(collapsed)}</ScrollArea>

          {/* Pinned Sidebar Footer: user summary + collapse button */}
          <div className="shrink-0 border-t border-sidebar-border p-2.5">
            {!collapsed ? (
              <div className="flex items-center gap-2.5 rounded-lg bg-muted-bg/70 px-2.5 py-2">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-brand/15 text-xs font-semibold text-brand">
                  {initialsOf(user.fullName)}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-semibold text-foreground">{user.fullName}</p>
                  <p className="truncate text-[11px] text-muted-foreground">
                    {user.roleLabel} · {user.departmentCode}
                  </p>
                </div>
              </div>
            ) : (
              <Tooltip>
                <TooltipTrigger asChild>
                  <div className="mx-auto flex size-9 items-center justify-center rounded-full bg-brand/15 text-xs font-semibold text-brand">
                    {initialsOf(user.fullName)}
                  </div>
                </TooltipTrigger>
                <TooltipContent side="right">
                  {user.fullName} ({user.roleLabel})
                </TooltipContent>
              </Tooltip>
            )}
          </div>
        </aside>

        {/* Mobile Drawer Sidebar */}
        <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
          <SheetContent side="left" className="p-0">
            <SheetHeader className="h-14 justify-center">
              <SheetTitle className="flex items-center gap-2">
                <span className="flex size-7 items-center justify-center rounded-md bg-brand text-white">
                  <Package2 className="size-4" />
                </span>
                Poly Packaging ERP
              </SheetTitle>
            </SheetHeader>
            <ScrollArea className="flex-1 min-h-0">
              {renderNavList(false, () => setMobileOpen(false))}
            </ScrollArea>
          </SheetContent>
        </Sheet>

        {/* Right Column: Sticky Top Header + Scrollable Main Content */}
        <div
          className={cn(
            "flex min-w-0 flex-1 flex-col",
            isAssistantRoute && "h-svh overflow-hidden",
          )}
        >
          <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-surface/95 px-4 backdrop-blur supports-[backdrop-filter]:bg-surface/85 md:px-6">
            <div className="flex min-w-0 items-center gap-2">
              {/* Mobile sheet trigger */}
              <Button
                type="button"
                variant="ghost"
                size="icon"
                data-testid="mobile-menu-trigger"
                className="md:hidden"
                onClick={() => setMobileOpen(true)}
                aria-label="Open navigation menu"
              >
                <Menu className="size-4" />
              </Button>

              {/* Desktop sidebar collapse trigger */}
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    data-testid="sidebar-toggle"
                    className="hidden md:inline-flex text-muted-foreground hover:text-foreground"
                    onClick={toggleCollapsed}
                    aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
                  >
                    {collapsed ? (
                      <PanelLeftOpen className="size-4" />
                    ) : (
                      <PanelLeftClose className="size-4" />
                    )}
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="bottom">
                  {collapsed ? "Expand sidebar (Ctrl+B)" : "Collapse sidebar (Ctrl+B)"}
                </TooltipContent>
              </Tooltip>

              <Separator orientation="vertical" className="hidden h-5 md:block" />

              {/* Breadcrumb */}
              <div className="flex min-w-0 items-center gap-1.5 text-sm">
                <span className="hidden text-muted-foreground sm:inline">{crumb.section}</span>
                <span className="hidden text-muted-foreground/50 sm:inline">/</span>
                <span className="truncate font-semibold text-foreground">{crumb.label}</span>
              </div>
            </div>

            <div className="flex items-center gap-2.5 md:gap-3">
              {user.canUseAssistant && !isAssistantRoute ? (
                <Button asChild variant="outline" size="sm" className="hidden sm:inline-flex border-brand/25 text-brand hover:bg-accent hover:text-brand-strong">
                  <Link href="/assistant">
                    <Sparkles className="size-3.5" />
                    Ask AI
                  </Link>
                </Button>
              ) : null}

              <div className="hidden text-right sm:block" data-testid="current-user">
                <p className="text-xs font-semibold leading-tight text-foreground">
                  {user.fullName}
                </p>
                <p className="text-[11px] text-muted-foreground">
                  {user.roleLabel} · {user.employeeId}
                </p>
              </div>
              <LogoutButton />
            </div>
          </header>

          <main
            className={cn(
              "min-w-0 flex-1",
              isAssistantRoute ? "flex min-h-0 flex-col overflow-hidden p-0" : "p-4 md:p-6",
            )}
          >
            {children}
          </main>
        </div>
      </div>
    </TooltipProvider>
  );
}

function SidebarNavItem({
  item,
  active,
  compact,
  onNavigate,
}: {
  item: NavItem;
  active: boolean;
  compact: boolean;
  onNavigate?: () => void;
}) {
  const Icon = ICON_MAP[item.href] ?? FileText;

  if (!item.available) {
    const disabledNode = (
      <span
        aria-disabled="true"
        title="Planned for a later milestone"
        className={cn(
          "flex items-center rounded-md text-sm text-muted-foreground/70 select-none",
          compact ? "justify-center p-2" : "justify-between px-2.5 py-1.5",
        )}
      >
        <span className="flex items-center gap-2.5 min-w-0">
          <Icon className="size-4 shrink-0 opacity-60" />
          {!compact ? <span className="truncate">{item.label}</span> : null}
        </span>
        {!compact ? (
          <Badge variant="muted" className="px-1.5 py-0 text-[10px] font-semibold uppercase">
            Soon
          </Badge>
        ) : null}
      </span>
    );

    if (compact) {
      return (
        <Tooltip>
          <TooltipTrigger asChild>{disabledNode}</TooltipTrigger>
          <TooltipContent side="right">{item.label} (Soon)</TooltipContent>
        </Tooltip>
      );
    }
    return disabledNode;
  }

  const linkNode = (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      className={cn(
        "group relative flex items-center rounded-md text-sm transition-colors outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring",
        compact ? "justify-center p-2" : "gap-2.5 px-2.5 py-1.5",
        active
          ? "bg-sidebar-accent font-semibold text-sidebar-accent-foreground"
          : "font-medium text-sidebar-foreground/85 hover:bg-muted-bg hover:text-foreground",
      )}
    >
      <Icon
        className={cn(
          "size-4 shrink-0 transition-colors",
          active ? "text-brand" : "text-muted-foreground group-hover:text-foreground",
        )}
      />
      <span className={compact ? "sr-only" : "truncate flex-1"}>{item.label}</span>
    </Link>
  );

  if (compact) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>{linkNode}</TooltipTrigger>
        <TooltipContent side="right">{item.label}</TooltipContent>
      </Tooltip>
    );
  }
  return linkNode;
}
