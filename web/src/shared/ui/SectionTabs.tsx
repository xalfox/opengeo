type Tab<T extends string> = {
  id: T;
  label: string;
};

type Props<T extends string> = {
  label: string;
  value: T;
  tabs: Array<Tab<T>>;
  onChange: (id: T) => void;
};

export function SectionTabs<T extends string>({ label, value, tabs, onChange }: Props<T>) {
  return (
    <div className="section-tabs" role="tablist" aria-label={label}>
      {tabs.map((tab) => {
        const active = tab.id === value;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={active}
            className={active ? "section-tab is-active" : "section-tab"}
            onClick={() => onChange(tab.id)}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}
