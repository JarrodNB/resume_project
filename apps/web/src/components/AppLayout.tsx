/** The workspace frame: a black signage band across the top, then the page and quiet legal links.
 * The band holds the brand, the few sections (see `workspaceSections.ts`), notifications and the
 * account menu. A section with several pages shows them as tabs under the band, and detail routes
 * keep their parent tab selected. Demo accounts get a quiet banner under it and the voice guide's controls;
 * the layout shares one `GuideWorkContext` hub so pages can tell a running tour about AI work. On small screens the sections drop to a second band row that
 * scrolls sideways. In focus mode (a live interview) the band shrinks to a slim bar with a way out.
 */
import { useEffect, useRef, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'
import { ArrowLeft } from 'lucide-react'
import { useAuth } from '@/features/auth/useAuth'
import { TaskNotifications } from '@/features/ai-tasks/TaskNotifications'
import { DemoBanner } from '@/features/demo/DemoBanner'
import { DemoGuidePanel } from '@/features/demo-guide/DemoGuidePanel'
import { createGuideWorkHub, GuideWorkContext } from '@/features/demo-guide/guideWork'
import { PRODUCT_NAME } from '@/lib/productName'
import { cn } from '@/lib/utils'
import { AccountMenu } from './AccountMenu'
import { FocusModeContext } from './focusModeContext'
import { locateWorkspacePage, WORKSPACE_SECTIONS } from './workspaceSections'

/** The voice guide's `data-tour` anchors on the main navigation (see features/demo-guide). */
const NAV_TOUR_ANCHORS: Record<string, string | undefined> = { Library: 'nav-library', Jobs: 'nav-jobs', Practice: 'nav-practice', Chat: 'nav-chat' }

export function AppLayout() {
  const { user, taskOutcomeCursor } = useAuth()
  const { pathname } = useLocation()
  const { section: currentSection, tab: currentTab } = locateWorkspacePage(pathname)
  const tabsRef = useRef<HTMLElement>(null)
  const [focused, setFocused] = useState(false)
  const [guideWork] = useState(createGuideWorkHub)

  // Keep the selected tab in view when the tab row overflows on small screens.
  useEffect(() => {
    const tabs = tabsRef.current
    const activeTab = tabs?.querySelector<HTMLElement>('[aria-current="page"]')
    if (tabs && activeTab && tabs.scrollWidth > tabs.clientWidth) {
      tabs.scrollLeft = activeTab.offsetLeft - tabs.offsetLeft - (tabs.clientWidth - activeTab.clientWidth) / 2
    }
  }, [pathname])

  // Focus mode swaps only the chrome. The page itself keeps its place in the tree, so a live
  // interview (and any recording in progress) is never remounted when focus turns on or off.
  return (
    <GuideWorkContext value={guideWork}>
    <div className={cn('workspace', focused && 'is-focused')}>
      <a className="skip-link" href="#main-content">Skip to content</a>
      {focused ? (
        <header className="focus-bar">
          <Link to="/practice/interviews" className="focus-bar-exit"><ArrowLeft aria-hidden /> Leave interview room</Link>
          <span className="focus-bar-brand"><span className="band-bullet" aria-hidden />{PRODUCT_NAME}</span>
        </header>
      ) : <>
        <header className="signage-band">
          <div className="signage-band-inner">
            <Link to="/" className="band-brand" aria-label={`${PRODUCT_NAME} home`}>
              <span className="band-bullet" aria-hidden />
              {PRODUCT_NAME}
            </Link>
            <nav className="band-nav" aria-label="Main navigation">
              {WORKSPACE_SECTIONS.map((section) => {
                const isCurrent = section === currentSection
                return (
                  <Link
                    key={section.label}
                    to={section.tabs[0].to}
                    aria-current={isCurrent ? 'page' : undefined}
                    className={cn('band-nav-link', isCurrent && 'is-active')}
                    data-tour={NAV_TOUR_ANCHORS[section.label]}
                  >
                    {section.label}
                  </Link>
                )
              })}
            </nav>
            <div className="band-tools">
              {user && <TaskNotifications key={user.id} userId={user.id} initialCursor={taskOutcomeCursor} />}
              <AccountMenu />
            </div>
          </div>
        </header>
        {currentSection && currentSection.tabs.length > 1 && (
          <nav ref={tabsRef} className="section-tabs" aria-label={`${currentSection.label} pages`}>
            <span className="section-tabs-label" aria-hidden>{currentSection.label}</span>
            {currentSection.tabs.map((tab) => (
              <Link
                key={tab.to}
                to={tab.to}
                aria-current={tab === currentTab ? 'page' : undefined}
                className={cn('section-tab', tab === currentTab && 'is-active')}
              >
                {tab.label}
              </Link>
            ))}
          </nav>
        )}
        <DemoBanner />
      </>}
      {/* Outside the focus switch, so a guided tour's room survives focus mode turning on or off. */}
      <DemoGuidePanel />
      <div className="workspace-body">
        <main id="main-content" tabIndex={-1} className="workspace-content">
          <FocusModeContext value={setFocused}><Outlet /></FocusModeContext>
        </main>
      </div>
      {!focused && (
        <footer className="mt-auto border-t px-4 py-4 text-sm text-muted-foreground sm:px-6 lg:px-12">
          <div className="mx-auto flex max-w-[1344px] flex-wrap items-center justify-between gap-x-8 gap-y-2">
            <span>{PRODUCT_NAME}</span>
            <nav aria-label="Legal" className="flex gap-6">
              <Link to="/privacy" className="inline-flex min-h-11 items-center underline underline-offset-4 hover:text-foreground">Privacy</Link>
              <Link to="/terms" className="inline-flex min-h-11 items-center underline underline-offset-4 hover:text-foreground">Terms</Link>
            </nav>
          </div>
        </footer>
      )}
    </div>
    </GuideWorkContext>
  )
}
