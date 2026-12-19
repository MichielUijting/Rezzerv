import Button from '../../ui/Button'

const AREAS = [
  { key: 'identity', title: 'Identificeren' },
  { key: 'matching', title: 'Matchen', requiresMatchingPermission: true },
  { key: 'classify', title: 'Classificeren' },
  { key: 'synonyms', title: 'Synoniemen' },
  { key: 'exclusions', title: 'Uitsluitingen', requiresExclusionPermission: true },
]

export default function ClassificationWorkMonitor({ activeArea, onAreaChange, canMatch = false, canManageExclusions = false }) {
  return <nav aria-label="Artikelbeheer: werkgebieden" data-testid="classification-work-monitor">
    <div className="rz-article-management-areas">
      {AREAS.filter((area) => (!area.requiresMatchingPermission || canMatch)
        && (!area.requiresExclusionPermission || canManageExclusions)).map((area) => <Button key={area.key} type="button"
        variant={area.key === activeArea ? 'primary' : 'secondary'}
        aria-pressed={area.key === activeArea}
        onClick={() => onAreaChange(area.key)}>
        {area.title}
      </Button>)}
    </div>
    <div className="rz-article-management-workqueue-action">
      <Button type="button" variant={activeArea === 'workqueue' ? 'primary' : 'secondary'}
        aria-pressed={activeArea === 'workqueue'}
        onClick={() => onAreaChange('workqueue')}>
        Werkvoorraad
      </Button>
      <Button type="button" variant={activeArea === 'overview' ? 'primary' : 'secondary'}
        aria-pressed={activeArea === 'overview'}
        onClick={() => onAreaChange('overview')}>
        Overzicht
      </Button>
    </div>
  </nav>
}
