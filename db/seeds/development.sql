INSERT INTO jobs (
  source, external_id, source_url, application_url, company_name, title,
  description, location_text, workplace, employment_type, salary_min,
  salary_max, salary_currency, raw_payload
) VALUES
  (
    'outpost-development', 'anthropic-staff-product-designer',
    'https://example.com/jobs/anthropic-staff-product-designer',
    'https://example.com/apply/anthropic-staff-product-designer',
    'Anthropic', 'Staff Product Designer',
    'Lead the UX for next-generation AI interfaces and create clear workflows for complex systems.',
    'San Francisco, CA', 'hybrid', 'Full-time', 180000, 240000, 'USD',
    '{"matchScore": 94, "matches": ["Complex systems", "Product strategy", "Prototyping"], "missing": "Data visualization tooling", "color": "violet"}'::jsonb
  ),
  (
    'outpost-development', 'linear-senior-ux-engineer',
    'https://example.com/jobs/linear-senior-ux-engineer',
    'https://example.com/apply/linear-senior-ux-engineer',
    'Linear', 'Senior UX Engineer',
    'Build polished, high-performance product experiences and evolve a mature component system.',
    'United States', 'remote', 'Full-time', 155000, 205000, 'USD',
    '{"matchScore": 88, "matches": ["React", "Design systems", "Interaction design"], "missing": "Electron experience", "color": "cyan"}'::jsonb
  ),
  (
    'outpost-development', 'stripe-frontend-design-systems',
    'https://example.com/jobs/stripe-frontend-design-systems',
    'https://example.com/apply/stripe-frontend-design-systems',
    'Stripe', 'Frontend Developer, Design Systems',
    'Build accessible primitives and scale a cohesive interface architecture across product surfaces.',
    'Seattle, WA', 'onsite', 'Full-time', 145000, 190000, 'USD',
    '{"matchScore": 72, "matches": ["JavaScript", "Accessibility", "Storybook"], "missing": "Web Components", "color": "slate"}'::jsonb
  ),
  (
    'outpost-development', 'notion-product-designer-growth',
    'https://example.com/jobs/notion-product-designer-growth',
    'https://example.com/apply/notion-product-designer-growth',
    'Notion', 'Product Designer, Growth',
    'Own high-impact growth journeys from discovery to activation with strong product thinking.',
    'New York, NY', 'hybrid', 'Full-time', 160000, 210000, 'USD',
    '{"matchScore": 86, "matches": ["Growth loops", "Figma", "Experimentation"], "missing": "SQL proficiency", "color": "amber"}'::jsonb
  )
ON CONFLICT (source, external_id) WHERE external_id IS NOT NULL DO UPDATE SET
  source_url = EXCLUDED.source_url,
  application_url = EXCLUDED.application_url,
  company_name = EXCLUDED.company_name,
  title = EXCLUDED.title,
  description = EXCLUDED.description,
  location_text = EXCLUDED.location_text,
  workplace = EXCLUDED.workplace,
  employment_type = EXCLUDED.employment_type,
  salary_min = EXCLUDED.salary_min,
  salary_max = EXCLUDED.salary_max,
  salary_currency = EXCLUDED.salary_currency,
  raw_payload = EXCLUDED.raw_payload,
  status = 'active';
