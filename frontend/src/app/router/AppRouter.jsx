import React from 'react'
import Card from '../../ui/Card.jsx'
import Button from '../../ui/Button.jsx'
import { Navigate, RouterProvider, createBrowserRouter, useNavigate, useParams } from 'react-router-dom'
import ArticlePageResponsive from '../../features/articles/ArticlePageResponsive.jsx'
import ForgotPasswordPage from '../../features/auth/ForgotPasswordPage.jsx'
import InvitationAcceptancePage from '../../features/auth/InvitationAcceptancePage.jsx'
import LoginPage from '../../features/auth/LoginPage'
import RegisterPage from '../../features/auth/RegisterPage'
import ResetPasswordPage from '../../features/auth/ResetPasswordPage.jsx'
import HomePage from '../../features/home/HomePage'
import DashboardDetailPage from '../../features/home/DashboardDetailPage.jsx'
import MobileMorePage from '../../features/home/MobileMorePage.jsx'
import OnboardingPage from '../../features/onboarding/OnboardingPage.jsx'
import {
  shouldOfferStoreConnectionOnboarding,
  fetchStoreOnboardingProgress,
  hasStoreOnboardingToResume,
  isFinishedStoreResult,
} from '../../features/onboarding/onboardingStoreConnections.js'
import PlatformCapabilityPage from '../../features/platform/PlatformCapabilityPage.jsx'
import IpOwnerSuperusersPage from '../../features/platform/IpOwnerSuperusersPage.jsx'
import { PLATFORM_NAVIGATION_ITEMS } from '../../features/platform/platformNavigation.js'
import ReceiptsPage from '../../features/receipts/ReceiptsPage'
import StoreBatchDetailPage from '../../features/purchaseImport/StoreBatchDetailPage.jsx'
import KassaPage from '../../features/kassa/KassaPage.jsx'
import SettingsPage from '../../features/settings/SettingsPage'
import SettingsCapabilitiesPage from '../../features/settings/SettingsCapabilitiesPage.jsx'
import SettingsArticleFieldsPage from '../../features/settings/SettingsArticleFieldsPage'
import SettingsArticleGroupsPage from '../../features/settings/SettingsArticleGroupsPage'
import SettingsHouseholdAutomationPage from '../../features/settings/SettingsHouseholdAutomationPage'
import SettingsAlmostOutPage from '../../features/settings/SettingsAlmostOutPage'
import SettingsStoreImportPage from '../../features/settings/SettingsStoreImportPage'
import SettingsHouseholdPage from '../../features/settings/SettingsHouseholdPage'
import SettingsHouseholdProfilePage from '../../features/settings/SettingsHouseholdProfilePage.jsx'
import SettingsAuthorizationPage from '../../features/settings/SettingsAuthorizationPage.jsx'
import SettingsLocationsRoutePage from '../../features/settings/SettingsLocationsRoutePage.jsx'
import SettingsMyAccountPage from '../../features/settings/SettingsMyAccountPage.jsx'
import SettingsMyHouseholdsPage from '../../features/settings/SettingsMyHouseholdsPage.jsx'
import SettingsAccessibilityPage from '../../features/settings/SettingsAccessibilityPage.jsx'
import SettingsHelpAboutPage from '../../features/settings/SettingsHelpAboutPage.jsx'
import SettingsPrivacyDataSharingPage from '../../features/settings/SettingsPrivacyDataSharingPage'
import StoreConnectionsPage from '../../features/storeConnections/StoreConnectionsPage.jsx'
import { SETTINGS_ROOT_POLICY, getSettingsTile } from '../../features/settings/settingsNavigation.js'
import VoorraadResponsive from '../../pages/VoorraadResponsive.jsx'
import ScannerLabPage from '../../pages/ScannerLabPage.jsx'
import ReceiptReviewPreviewPage from '../../pages/ReceiptReviewPreviewPage.jsx'
import IncidentalPurchasePage from '../../features/purchaseImport/IncidentalPurchasePage.jsx'
import AlmostOutResponsive from '../../features/almostOut/AlmostOutResponsive.jsx'
import ArticleSynonymsPage from '../../features/articleSynonyms/ArticleSynonymsPage.jsx'
import SynonymAnalysisPage from '../../features/articleSynonyms/SynonymAnalysisPage.jsx'
import ExternalDatabases2Page from '../../features/externalDatabases/ExternalDatabases2Page.jsx'
import BarcodeImportReview from '../../features/externalDatabases/BarcodeImportReview.jsx'
import OffManualSearchPage from '../../features/externalDatabases/OffManualSearchPage.jsx'
import ProductGroupsPage from '../../features/productGroups/ProductGroupsPage.jsx'
import LoyaltyStampsPage from '../../features/loyaltyStamps/LoyaltyStampsPage.jsx'
import CatalogResponsive from '../../features/catalog/CatalogResponsive.jsx'
import CatalogDetailPageV2 from '../../features/catalog/CatalogDetailPageV2.jsx'
import CatalogGpcActionPage from '../../features/catalog/CatalogGpcActionPage.jsx'
import CbsClassificationPage from '../../features/catalog/CbsClassificationPage.jsx'
import HouseholdSupportPage from '../../features/support/HouseholdSupportPage.jsx'
import PlatformSupportPage from '../../features/support/PlatformSupportPage.jsx'
import ShoppingResponsive from '../../features/shopping/ShoppingResponsive.jsx'
import SuperuserControlPage from '../../features/superuser/SuperuserControlPage.jsx'
import { clearAuthSession } from '../../lib/authSession.js'
import AuthGuard from './AuthGuard'
import FrontteamGuard from './FrontteamGuard'
import PermissionGuard from './PermissionGuard'
import SettingsGuard from './SettingsGuard'
import SuperuserGuard from './SuperuserGuard.jsx'
import MobileAppChrome from '../MobileAppChrome.jsx'

function InvitationStartupRoute() {
  const navigate = useNavigate()
  React.useEffect(() => {
    let cancelled = false
    async function resume() {
      const standalone = Boolean(window.matchMedia?.('(display-mode: standalone)').matches || window.navigator.standalone)
      let target = '/login'
      if (standalone) {
        try {
          const result = await fetch('/api/household/invitations/accept/resume-install', {
            credentials: 'same-origin', cache: 'no-store',
          })
          const data = result.ok ? await result.json() : null
          if (/^\/uitnodiging\/[A-Za-z0-9_-]{43}$/.test(data?.invitation_path || '')) target = data.invitation_path
        } catch { /* Ordinary login remains available. */ }
      }
      if (!cancelled) navigate(target, { replace: true })
    }
    void resume()
    return () => { cancelled = true }
  }, [navigate])
  return null
}

function LoginRoute() {
  const navigate = useNavigate()
  async function handleLogin() {
    // Only unfinished selections seeded for new households are resumed.
    // Existing households and users without store-management permission
    // retain their normal dashboard route.
    try {
      const progress = await fetchStoreOnboardingProgress()
      navigate(hasStoreOnboardingToResume(progress) ? '/onboarding/winkels' : '/home', { replace: true })
    } catch {
      navigate('/home', { replace: true })
    }
  }
  return <LoginPage onLoggedIn={handleLogin} />
}

function RegisterRoute() {
  const navigate = useNavigate()
  function handleRegistered() {
    // A successful new registration always uses the household/receipt defaults.
    // Never silently fall back to Home because optional response fields are absent.
    navigate('/onboarding/winkels', { replace: true })
  }
  return <RegisterPage onRegistered={handleRegistered} />
}

function OnboardingRoute() {
  const navigate = useNavigate()
  function handleUseCaseSelected(completedOnboarding) {
    navigate(shouldOfferStoreConnectionOnboarding(completedOnboarding) ? '/onboarding/winkels' : '/home', { replace: true })
  }
  return <OnboardingPage onUseCaseSelected={handleUseCaseSelected} />
}

function OnboardingStoresRoute() {
  const navigate = useNavigate()
  const [status, setStatus] = React.useState('checking')
  const [error, setError] = React.useState('')
  const [retryAttempt, setRetryAttempt] = React.useState(0)
  React.useEffect(() => {
    let cancelled = false
    setStatus('checking')
    setError('')
    fetchStoreOnboardingProgress().then(progress => {
      if (cancelled) return
      if (progress?.available === true && (progress.personal !== true || progress.pending === true)) {
        setStatus('ready')
      } else {
        // Only a successful server response can declare onboarding completed
        // or unavailable; a failed request is never equivalent to that state.
        navigate('/home', { replace: true })
      }
    }).catch(err => {
      if (!cancelled) {
        setError(err?.message || 'De winkelonboarding kon niet worden opgehaald.')
        setStatus('error')
      }
    })
    return () => { cancelled = true }
  }, [navigate, retryAttempt])
  if (status === 'error') return (
    <div className="rz-screen"><div className="rz-content"><div className="rz-content-inner">
      <Card><p data-testid="store-onboarding-route-error" role="alert">{error}</p>
        <Button type="button" onClick={() => setRetryAttempt(value => value + 1)} data-testid="store-onboarding-route-retry">Opnieuw proberen</Button>
      </Card>
    </div></div></div>
  )
  return status === 'ready' ? <StoreConnectionsPage onboardingMode onFinish={() => navigate('/home', { replace: true })} /> : null
}

// Recover a misplaced AH callback only when the authenticated household has
// an unfinished first-store selection. Ordinary Settings visits stay unchanged.
function SettingsStoreConnectionsRoute() {
  const navigate = useNavigate()
  const [checking, setChecking] = React.useState(() => ['connected', 'error'].includes(new URLSearchParams(window.location.search).get('ah')))
  React.useEffect(() => {
    if (!checking) return undefined
    let cancelled = false
    fetchStoreOnboardingProgress().then(progress => {
      if (cancelled) return
      if (hasStoreOnboardingToResume(progress) && progress.selected.includes('ah') && !isFinishedStoreResult(progress.results?.ah)) {
        const outcome = new URLSearchParams(window.location.search).get('ah')
        navigate('/onboarding/winkels?ah=' + encodeURIComponent(outcome), { replace: true })
      } else {
        setChecking(false)
      }
    }).catch(() => { if (!cancelled) setChecking(false) })
    return () => { cancelled = true }
  }, [checking, navigate])
  return checking ? null : <StoreConnectionsPage />
}

function ResetSessionRoute() {
  React.useEffect(() => {
    clearAuthSession()
    window.location.replace('/login')
  }, [])
  return null
}

function LegacyReceiptBatchRouteRedirect() {
  const { batchId = '' } = useParams()
  const target = batchId ? `/kassabonnen?batch=${encodeURIComponent(batchId)}` : '/kassabonnen'
  return <Navigate to={target} replace />
}

function LegacyReceiptLineRouteRedirect() {
  const { batchId = '' } = useParams()
  const target = batchId ? `/kassabonnen?batch=${encodeURIComponent(batchId)}` : '/kassabonnen'
  return <Navigate to={target} replace />
}

function Protected({ children, allowNone = false }) {
  return <AuthGuard allowNone={allowNone}><MobileAppChrome>{children}</MobileAppChrome></AuthGuard>
}

function ProtectedFrontteam({ children }) {
  return <AuthGuard><MobileAppChrome><FrontteamGuard>{children}</FrontteamGuard></MobileAppChrome></AuthGuard>
}

function ProtectedPermission({ permission, children, message, allowNone = false }) {
  return (
    <AuthGuard allowNone={allowNone}>
      <MobileAppChrome>
        <PermissionGuard permission={permission} message={message}>{children}</PermissionGuard>
      </MobileAppChrome>
    </AuthGuard>
  )
}

function ProtectedSettingsRoute({ children, settingKey = null }) {
  const policy = settingKey ? getSettingsTile(settingKey) : SETTINGS_ROOT_POLICY
  if (!policy) return <Navigate to="/home" replace />

  const content = policy.permission ? (
    <PermissionGuard
      permission={policy.permission}
      message={`Je hebt geen toegang tot ${policy.title || 'deze instelling'}.`}
    >
      {children}
    </PermissionGuard>
  ) : children

  return (
    <AuthGuard>
      <MobileAppChrome>
        <SettingsGuard
          allowViewer={policy.allowViewer}
          allowedContexts={policy.allowedContexts}
        >
          {content}
        </SettingsGuard>
      </MobileAppChrome>
    </AuthGuard>
  )
}

function ProtectedSuperuser({ children }) {
  return <AuthGuard><MobileAppChrome><SuperuserGuard>{children}</SuperuserGuard></MobileAppChrome></AuthGuard>
}

const platformRoutes = PLATFORM_NAVIGATION_ITEMS.map((item) => ({
  path: item.route,
  element: (
    <ProtectedPermission
      permission={item.permission}
      allowNone
      message={`Je hebt geen toegang tot ${item.label}.`}
    >
      {item.key === 'support' ? <PlatformSupportPage /> : <PlatformCapabilityPage item={item} />}
    </ProtectedPermission>
  ),
}))

const router = createBrowserRouter([
  { path: '/login', element: <LoginRoute /> },
  { path: '/registreren', element: <RegisterRoute /> },
  { path: '/wachtwoord-vergeten', element: <ForgotPasswordPage /> },
  { path: '/wachtwoord-herstellen', element: <ResetPasswordPage /> },
  { path: '/uitnodiging/:token', element: <InvitationAcceptancePage /> },
  { path: '/reset-session', element: <ResetSessionRoute /> },
  { path: '/', element: <InvitationStartupRoute /> },
  { path: '/onboarding', element: <Protected><OnboardingRoute /></Protected> },
  { path: '/onboarding/winkels', element: <Protected><OnboardingStoresRoute /></Protected> },
  { path: '/home', element: <Protected allowNone><HomePage /></Protected> },
  { path: '/ip-eigenaar/superusers', element: <ProtectedPermission permission="platform.special_roles.manage" allowNone message="Alleen de IP-eigenaar kan Superusers beheren."><IpOwnerSuperusersPage /></ProtectedPermission> },
  { path: '/dashboard/:metric', element: <Protected><DashboardDetailPage /></Protected> },
  { path: '/meer', element: <Protected><MobileMorePage /></Protected> },
  ...platformRoutes,
  { path: '/meldingen', element: <Protected><HouseholdSupportPage /></Protected> },
  { path: '/superuser', element: <ProtectedSuperuser><SuperuserControlPage /></ProtectedSuperuser> },
  { path: '/superuser/meldingen', element: <ProtectedPermission permission="platform.support_access.read" allowNone message="Je hebt geen toegang tot Platformbeheer / Meldingen."><Navigate to="/platform/meldingen" replace /></ProtectedPermission> },
  { path: '/voorraad', element: <Protected><VoorraadResponsive /></Protected> },
  { path: '/bijna-op', element: <Protected><AlmostOutResponsive /></Protected> },
  { path: '/winkelen', element: <ProtectedPermission permission="shopping_list.view" message="Je rol mag Winkelen niet bekijken."><ShoppingResponsive /></ProtectedPermission> },
  { path: '/spaartegoeden', element: <Protected><LoyaltyStampsPage /></Protected> },
  { path: '/productgroepen', element: <Protected><ProductGroupsPage /></Protected> },
  { path: '/voorraad/incidentele-aankoop', element: <Protected><IncidentalPurchasePage /></Protected> },
  { path: '/dev/scanner-lab', element: <Protected><ScannerLabPage /></Protected> },
  { path: '/dev/receipt-review-preview', element: <Protected><ReceiptReviewPreviewPage /></Protected> },
  { path: '/kassabonnen', element: <Protected><ReceiptsPage /></Protected> },
  { path: '/kassa', element: <Protected><KassaPage /></Protected> },
  { path: '/kassa/nieuw', element: <Protected><KassaPage /></Protected> },
  { path: '/artikelsynoniemen', element: <ProtectedFrontteam><ArticleSynonymsPage /></ProtectedFrontteam> },
  { path: '/catalogus/synoniemenanalyse', element: <ProtectedFrontteam><SynonymAnalysisPage /></ProtectedFrontteam> },
  { path: '/externe-databases-2', element: <ProtectedFrontteam><ExternalDatabases2Page /></ProtectedFrontteam> },
  { path: '/externe-databases-2/importeren', element: <ProtectedSuperuser><BarcodeImportReview /></ProtectedSuperuser> },
  { path: '/externe-databases-2/off-zoeken/:receiptItemId', element: <ProtectedFrontteam><OffManualSearchPage /></ProtectedFrontteam> },
  { path: '/catalogus', element: <Protected><CatalogResponsive /></Protected> },
  { path: '/catalogus/artikelclassificaties-toekennen', element: <ProtectedFrontteam><CbsClassificationPage /></ProtectedFrontteam> },
  { path: '/catalogus/shopify-beoordelen', element: <ProtectedFrontteam><Navigate to="/catalogus/artikelclassificaties-toekennen" replace /></ProtectedFrontteam> },
  { path: '/catalogus/gpc-classificeren', element: <ProtectedPermission permission="gpc.update" message="Je rol mag GPC bekijken, maar niet wijzigen."><CatalogGpcActionPage /></ProtectedPermission> },
  { path: '/catalogus/:globalProductId', element: <Protected><CatalogDetailPageV2 /></Protected> },
  { path: '/kassabon', element: <Protected><Navigate to="/kassa" replace /></Protected> },
  { path: '/import-kassabon', element: <Protected><Navigate to="/kassabonnen" replace /></Protected> },
  { path: '/kassabonnen/batch/:batchId', element: <Protected><StoreBatchDetailPage /></Protected> },
  { path: '/kassabonnen/batch/:batchId/regel/:receiptLineId', element: <Protected><LegacyReceiptLineRouteRedirect /></Protected> },
  { path: '/voorraad/:articleId', element: <Protected><ArticlePageResponsive /></Protected> },
  { path: '/instellingen', element: <ProtectedSettingsRoute><SettingsPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/toegankelijkheid', element: <Protected><SettingsAccessibilityPage /></Protected> },
  { path: '/instellingen/mijn-account', element: <ProtectedSettingsRoute settingKey="account"><SettingsMyAccountPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/mijn-huishoudens', element: <ProtectedSettingsRoute settingKey="my-households"><SettingsMyHouseholdsPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/mogelijkheden', element: <ProtectedSettingsRoute settingKey="capabilities"><SettingsCapabilitiesPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/artikeldetails/veldzichtbaarheid', element: <ProtectedSettingsRoute settingKey="article-details"><SettingsArticleFieldsPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/artikelgroepen', element: <ProtectedSettingsRoute settingKey="article-groups"><SettingsArticleGroupsPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/privacy-datadeling', element: <ProtectedSettingsRoute settingKey="privacy-data-sharing"><SettingsPrivacyDataSharingPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/hulp-over', element: <ProtectedSettingsRoute settingKey="help-about"><SettingsHelpAboutPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/huishoudautomatisering', element: <ProtectedSettingsRoute settingKey="household-automation"><SettingsHouseholdAutomationPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/bijna-op-voorspelling', element: <ProtectedSettingsRoute settingKey="almost-out"><SettingsAlmostOutPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/winkelimport', element: <ProtectedSettingsRoute settingKey="store-import"><SettingsStoreImportPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/winkelkoppelingen', element: <ProtectedSettingsRoute settingKey="store-connections"><SettingsStoreConnectionsRoute /></ProtectedSettingsRoute> },
  { path: '/instellingen/huishoudprofiel', element: <ProtectedSettingsRoute settingKey="household-profile"><SettingsHouseholdProfilePage /></ProtectedSettingsRoute> },
  { path: '/instellingen/huishouden', element: <ProtectedSettingsRoute settingKey="household"><SettingsHouseholdPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/frontteam', element: <ProtectedSuperuser><Navigate to="/superuser" replace /></ProtectedSuperuser> },
  { path: '/instellingen/huishouden/autorisaties', element: <ProtectedSettingsRoute settingKey="authorizations"><SettingsAuthorizationPage /></ProtectedSettingsRoute> },
  { path: '/instellingen/locaties', element: <ProtectedSettingsRoute settingKey="locations"><SettingsLocationsRoutePage /></ProtectedSettingsRoute> },
  { path: '/instellingen/ruimtes', element: <ProtectedSettingsRoute settingKey="locations"><Navigate to="/instellingen/locaties" replace /></ProtectedSettingsRoute> },
  { path: '/instellingen/sublocaties', element: <ProtectedSettingsRoute settingKey="locations"><Navigate to="/instellingen/locaties" replace /></ProtectedSettingsRoute> },
  { path: '/admin', element: <ProtectedPermission permission="platform.test_fixtures.manage" allowNone message="De oude Admin-pagina is vervangen door Platformbeheer."><Navigate to="/platform/testfixtures" replace /></ProtectedPermission> },
  { path: '*', element: <Navigate to="/login" replace /> },
])

export default function AppRouter() {
  return <RouterProvider router={router} />
}
