import { isFeaturePathEnabled } from "./features";

export type NavItem = {
  to: string;
  label: string;
  description: string;
  adminOnly?: boolean;
};

export type NavGroup = {
  label: string;
  adminOnly?: boolean;
  items: NavItem[];
};

const ALL_NAV_GROUPS: NavGroup[] = [
  {
    label: "Trabajo",
    items: [
      {
        to: "/today",
        label: "Hoy",
        description: "Salud, anomalías, movers, gaps y oportunidades abiertas.",
      },
      {
        to: "/opportunities",
        label: "Oportunidades",
        description: "Gaps, caídas, contenido, PR/LB y estrategias a replicar.",
      },
    ],
  },
  {
    label: "Visibilidad",
    items: [
      {
        to: "/visibility",
        label: "Visibilidad",
        description: "Marca separada, denominador por motor, gaps de presencia y cuota de citas.",
      },
      {
        to: "/executive",
        label: "Ejecutivo",
        description: "Resumen semanal o mensual para dirección.",
      },
      {
        to: "/citations",
        label: "Citas",
        description: "URLs propias y de competidores citadas en respuestas.",
      },
      {
        to: "/brand-citations",
        label: "Citas de marca",
        description: "Citas del dominio configurado en el índice de Google AI Overview, fuera del set de prompts.",
      },
      {
        to: "/topics",
        label: "Topics",
        description: "SoV, presencia y gap por cluster temático.",
      },
      {
        to: "/detail",
        label: "Detalle prompts",
        description: "Visibilidad por prompt, alineada al mismo scope que Visibilidad.",
      },
    ],
  },
  {
    label: "Mercado",
    items: [
      {
        to: "/competitors",
        label: "Competidores",
        description: "SoV frente a tracked, inbox de descubiertos y playbook de rivales.",
      },
    ],
  },
  {
    label: "Operación",
    adminOnly: true,
    items: [
      {
        to: "/prompts",
        label: "Prompts",
        description: "Investiga keywords, genera candidatos y gestiona el catálogo activo.",
        adminOnly: true,
      },
      {
        to: "/runs",
        label: "Ejecuciones",
        description: "Lanza corridas SERP/LLM, revisa cobertura y recupera runs parciales.",
        adminOnly: true,
      },
      {
        to: "/live",
        label: "Live test",
        description: "Lanza un prompt contra DataForSEO y revisa AIO y LLM en tiempo real.",
        adminOnly: true,
      },
      {
        to: "/settings",
        label: "Sistema",
        description: "Usuarios, credenciales, presupuestos, alertas y salud del servicio.",
        adminOnly: true,
      },
    ],
  },
];

export const NAV_GROUPS: NavGroup[] = ALL_NAV_GROUPS.map((group) => ({
  ...group,
  items: group.items.filter((item) => isFeaturePathEnabled(item.to)),
})).filter((group) => group.items.length > 0);

export function findNavItem(pathname: string): NavItem {
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      if (item.to === pathname) return item;
    }
  }
  return NAV_GROUPS[0]?.items[0] ?? { to: "/today", label: "Hoy", description: "" };
}
