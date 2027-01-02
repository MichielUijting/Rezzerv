import useHouseholdLocationTracking from '../onboarding/useHouseholdLocationTracking.js'
import ArticlePage from './ArticlePage.jsx'
import MobileArticlePage from './MobileArticlePage.jsx'
import { useMobileAppViewport } from '../../app/mobileViewport.js'

export default function ArticlePageResponsive() {
  const { level } = useHouseholdLocationTracking()
  const isMobileViewport = useMobileAppViewport()

  if (isMobileViewport) {
    return <MobileArticlePage locationTrackingLevel={level} />
  }

  return <ArticlePage locationTrackingLevel={level} />
}
