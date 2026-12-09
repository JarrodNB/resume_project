/** The signed-in account menu: who is signed in (name if set, email), account security and data, light/dark theme, and sign out.
 * Demo accounts see "Demo account" instead of their placeholder email and no security or billing links.
 * Sits at the right of the signage band and shows the user's name, or their email if they gave no
 * name; phones show an icon instead. Signing out
 * replaces the session; a failure stays visible next to the menu.
 */
import { useState } from 'react'
import { Link } from 'react-router'
import { ChevronDown, CreditCard, LogOut, Moon, ShieldCheck, Sun, UserRound } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { useAuth } from '@/features/auth/useAuth'
import { isDemoUser } from '@/features/demo/demoAccount'
import { applyColorTheme, preferredColorTheme, type ColorTheme } from '@/lib/colorTheme'

export function AccountMenu() {
  const { user, signOut } = useAuth()
  const [theme, setTheme] = useState<ColorTheme>(preferredColorTheme)
  const [signingOut, setSigningOut] = useState(false)
  const [signOutError, setSignOutError] = useState(false)
  const demo = isDemoUser(user)
  const nextTheme: ColorTheme = theme === 'dark' ? 'light' : 'dark'

  function toggleTheme() {
    applyColorTheme(nextTheme, { remember: true })
    setTheme(nextTheme)
  }

  async function handleSignOut() {
    setSigningOut(true)
    setSignOutError(false)
    try { await signOut() } catch { setSignOutError(true) }
    finally { setSigningOut(false) }
  }

  return (
    <div className="workspace-account">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" className="account-menu-trigger" aria-label="Account menu">
            <UserRound className="account-menu-icon" aria-hidden />
            <span className="account-menu-email">{user?.name?.trim() || (demo ? 'Demo account' : user?.email) || 'Account'}</span>
            <ChevronDown className="account-menu-email" aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-56">
          {user && <DropdownMenuLabel className="account-menu-label">
            <span className="block text-xs font-normal text-muted-foreground">Signed in as</span>
            {user.name && <span className="block">{user.name}</span>}
            <span className="block break-all font-normal">{demo ? 'Demo account' : user.email}</span>
          </DropdownMenuLabel>}
          {!demo && <>
            <DropdownMenuItem asChild>
              <Link to="/account/security"><ShieldCheck aria-hidden /> Account and data</Link>
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <Link to="/account/billing"><CreditCard aria-hidden /> Plan &amp; billing</Link>
            </DropdownMenuItem>
          </>}
          <DropdownMenuItem onSelect={toggleTheme}>
            {theme === 'dark' ? <Sun aria-hidden /> : <Moon aria-hidden />} Switch to {nextTheme} theme
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem disabled={signingOut} onSelect={() => void handleSignOut()}>
            <LogOut aria-hidden /> Sign out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {signOutError && <p role="alert" className="account-menu-error">Could not sign out. Please try again.</p>}
    </div>
  )
}
