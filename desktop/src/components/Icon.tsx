export type IconName = "shelf" | "chart" | "gear" | "book" | "alert" | "check" | "file" | "plus" | "arrow" | "clock" | "film" | "back" | "stop";

const shapes = {
  shelf: <path d="M2 3h4v10H2zM8 3h4v10H8zM1 14h13" />,
  chart: <path d="M2 13V8m5 5V3m5 10V6M1 14h13" />,
  gear: <><circle cx="8" cy="8" r="2" /><path d="M8 1v2m0 10v2M1 8h2m10 0h2M3 3l1.5 1.5m7 7L13 13M3 13l1.5-1.5m7-7L13 3" /></>,
  book: <path d="M3 2.5h7.5a2 2 0 0 1 2 2v9H5a2 2 0 0 1-2-2zM3 11.5a2 2 0 0 1 2-2h7.5" />,
  alert: <><circle cx="8" cy="8" r="6" /><path d="M8 4.8v3.8M8 10.8v.4" /></>,
  check: <path d="M3.5 8.5l3 3 6-7" />,
  file: <path d="M3 2h8l2 2v10H3zM6 6h5M6 9h5M6 12h3" />,
  plus: <path d="M8 2v12M2 8h12" />,
  arrow: <path d="M2 8h12m-5-5 5 5-5 5" />,
  clock: <><path d="M8 2v6l4 2" /><circle cx="8" cy="8" r="6" /></>,
  film: <><rect x="2" y="3" width="12" height="10" /><path d="M5 3v10M11 3v10" /></>,
  back: <path d="M13 8H3m4-4L3 8l4 4" />,
  stop: <rect x="3" y="3" width="10" height="10" />,
};

export default function Icon({ name, className = "" }: { name: IconName; className?: string }) {
  return <svg className={`icon ${className}`} width="16" height="16" viewBox="0 0 16 16"
    fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {shapes[name]}
  </svg>;
}
