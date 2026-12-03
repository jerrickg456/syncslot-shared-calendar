# SyncSlot web app (Next.js 16 + Tailwind 4 + React Bits)

The visual calendar and manual scheduling UI. It has no AI chat. See the [root README](../README.md) for the full setup.

```bash
npm install
cp .env.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

- `src/components/screens/CalendarScreen.tsx`: Day/Week view, 4-second live polling, zone switcher, rail
- `src/components/calendar/EventModal.tsx`: create/edit/delete, live conflict check, one-click alternatives
- `src/components/reactbits/`: vendored React Bits components: Threads, BlurText, RotatingText, Magnet, StarBorder, GlareHover, SpotlightCard (landing); Dock, ShinyText, CountUp, AnimatedList, ClickSpark, ElectricBorder (calendar); Stepper, DecryptedText (Connect Claude)
