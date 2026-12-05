import type { SVGProps } from 'react'

export function CatIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 64 58" fill="none" aria-hidden="true" {...props}>
      <path
        d="M10 27 13 4 27 17Q32 15 38 17L52 4 55 28Q61 35 57 45C51 57 14 57 7 46Q2 36 10 27Z"
        fill="currentColor"
        fillOpacity=".1"
        stroke="currentColor"
        strokeWidth="2.4"
        strokeLinejoin="round"
      />
      <path
        d="m15 21 1-10 8 8m17 0 8-8 1 11"
        fill="#efb7bc"
        fillOpacity=".5"
        stroke="currentColor"
        strokeOpacity=".5"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <circle cx="22" cy="33" r="2.5" fill="currentColor" />
      <circle cx="42" cy="33" r="2.5" fill="currentColor" />
      <circle cx="18" cy="40" r="4" fill="#efb7bc" fillOpacity=".38" />
      <circle cx="46" cy="40" r="4" fill="#efb7bc" fillOpacity=".38" />
      <path
        d="m29 39 3 2 3-2m-3 2v3m0 0q-5 4-8 0m8 0q5 4 8 0M3 34l10 2M1 42l11-1m41-5 10-2m-10 7 10 1"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
    </svg>
  )
}
