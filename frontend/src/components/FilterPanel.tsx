import { Button, Label, MultiComboBox, MultiComboBoxItem, Option, Select, Tag } from '@ui5/webcomponents-react'
import { useDataset } from '../App'
import { KNOWLEDGE_LABELS } from '../api'

// Signavio-style filter bar: one dataset (= experiment) and case attribute filters.
const FIELDS: { key: string; label: string; format?: (v: string) => string }[] = [
  { key: 'knowledge', label: 'Knowledge', format: (v) => KNOWLEDGE_LABELS[v] || v },
  { key: 'model', label: 'Model' },
  { key: 'effort', label: 'Effort' },
  { key: 'packaging_required', label: 'Packaging required' },
  { key: 'component_order', label: 'Component order' },
  { key: 'status', label: 'Run status' },
  { key: 'conformant', label: 'Conformant (O1)' },
  { key: 'case_id', label: 'Case' },
]

export default function FilterPanel() {
  const { datasets, datasetId, setDatasetId, options, filters, setFilters, dataset } = useDataset()
  const active = Object.values(filters).filter((v) => v && v.length).length

  return (
    <div className="filterbar">
      <div className="filter-field dataset-field">
        <Label>Dataset (experiment)</Label>
        <Select
          onChange={(e) => setDatasetId(e.detail.selectedOption?.getAttribute('data-id') || '')}
          value={datasetId}
        >
          {datasets.map((d) => (
            <Option key={d.id} data-id={d.id} value={d.id} selected={d.id === datasetId}>
              {d.name}
              {d.synthetic ? ' [synthetic]' : ''}
            </Option>
          ))}
        </Select>
        {dataset && (
          <div className="dataset-tags">
            <Tag design="Information">{dataset.schema}</Tag>
            <Tag>{dataset.runs_finished} runs</Tag>
            {dataset.status !== 'finished' && <Tag design="Critical">{dataset.status}</Tag>}
            {dataset.synthetic_timestamps && <Tag design="Critical">order-only timestamps</Tag>}
          </div>
        )}
      </div>
      {FIELDS.filter((f) => (options[f.key] || []).length > 1).map((field) => (
        <div className="filter-field" key={field.key}>
          <Label>{field.label}</Label>
          <MultiComboBox
            placeholder="All"
            onSelectionChange={(e) => {
              const values = e.detail.items.map((item) => (item as HTMLElement).dataset.value || '')
              setFilters({ ...filters, [field.key]: values })
            }}
          >
            {(options[field.key] || []).map((value) => (
              <MultiComboBoxItem
                key={value}
                data-value={value}
                text={field.format ? field.format(value) : value}
                selected={(filters[field.key] || []).includes(value)}
              />
            ))}
          </MultiComboBox>
        </div>
      ))}
      {active > 0 && (
        <Button design="Transparent" icon="sys-cancel" onClick={() => setFilters({})}>
          Clear {active} filter{active > 1 ? 's' : ''}
        </Button>
      )}
    </div>
  )
}
