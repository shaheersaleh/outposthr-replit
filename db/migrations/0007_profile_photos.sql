ALTER TABLE users
  ADD COLUMN profile_photo bytea,
  ADD COLUMN profile_photo_content_type text,
  ADD COLUMN profile_photo_updated_at timestamptz,
  ADD CONSTRAINT users_profile_photo_metadata_consistent CHECK (
    (
      profile_photo IS NULL
      AND profile_photo_content_type IS NULL
      AND profile_photo_updated_at IS NULL
    )
    OR (
      profile_photo IS NOT NULL
      AND profile_photo_content_type IN ('image/jpeg', 'image/png', 'image/webp')
      AND profile_photo_updated_at IS NOT NULL
      AND octet_length(profile_photo) <= 2097152
    )
  );
