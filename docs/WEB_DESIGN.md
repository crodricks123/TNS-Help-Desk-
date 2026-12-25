# Web design and device compatibility

## Product design intent

TNS Help Desk is an organization-wide employee support service. The interface keeps the employee's next task clear: search help, raise a ticket, follow its status, or take an authorized support action. Employee, Ticket Admin, Manager, Director and System Admin views use the same visual system; API permissions continue to determine which actions and records are available.

The current implementation remains a server-rendered FastAPI application with semantic HTML, vanilla JavaScript modules and CSS. This redesign does not introduce a frontend framework or change the ticket workflows, API, database or role permissions.

## Visual system

- **Brand color:** `#8B008B` for primary actions, active navigation, focus accents and key highlights. Plum tints support surfaces and backgrounds; the brand color is not used as body text on white.
- **Surfaces:** light plum page canvas, white content panels, low contrast borders and a deep-plum workspace navigation. The optional dark theme uses deep neutral plum surfaces with a lighter magenta accent.
- **Typography:** system UI fonts, readable line lengths, responsive heading sizes and regular sentence case.
- **Controls:** touch-friendly buttons and fields, visible keyboard focus, clear disabled states and native form semantics.
- **Feedback:** existing loading, empty, error, success and status messaging remains in the page; color is not the only indicator of ticket priority or state.
- **Motion:** honor `prefers-reduced-motion`; interaction transitions remain brief and decorative motion is not required to use the app.

## Page and workflow consistency

- Public overview, searchable help, sign-in, access request and password reset share the brand, navigation and form styles.
- The authenticated workspace uses the same tokens across ticket intake, queues, reporting, profile and administration views.
- Role-specific navigation is preserved. Responsive CSS changes navigation and layout only; it does not grant or remove permissions.
- Tables retain their columns and can scroll horizontally on narrow displays. Forms and action groups reflow vertically when space is limited.

## Device and browser compatibility

The app is a responsive web application. It runs in a browser on desktop, tablet and phone; it is not a native iOS or Android application. The layout is designed from 320 CSS pixels and up, with representative breakpoints at 520, 720 and 999 pixels.

| Target | Compatibility target | Layout behavior |
| --- | --- | --- |
| Phone, 320–519 CSS px | Current iOS Safari and Android Chrome | Single-column forms and panels, horizontally scrollable workspace navigation and tables, stacked public-page actions |
| Large phone / small tablet, 520–719 CSS px | Current iOS Safari, Android Chrome, Chrome, Edge and Firefox | Reflowed dashboards, two-column summary metrics where space permits, single-column ticket forms |
| Tablet, 720–999 CSS px | Current Safari, Chrome, Edge and Firefox | Compact workspace navigation; dashboard grids collapse as needed |
| Desktop, 1000 CSS px and wider | Current Chrome, Edge, Firefox and Safari | Persistent side navigation and full workspace layout |

“Current” means the latest stable browser release and its previous major release. The app depends on standard HTML, CSS Grid/Flexbox, CSS custom properties, Fetch, `Promise`, `URLSearchParams`, and browser support for `100svh` with a `100vh` fallback in the base layout. JavaScript is required for sign-in, ticket operations, search and live interactions; public content structure and form labels remain standard HTML.
