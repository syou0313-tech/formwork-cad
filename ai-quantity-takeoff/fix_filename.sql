
-- Update the drawing filename to match what the backend expects
UPDATE drawings 
SET filename = 'default_drawing' 
WHERE id = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';

-- Ensure the annotation is linked correctly (it should be allowed by FK)
-- Re-insert checking
