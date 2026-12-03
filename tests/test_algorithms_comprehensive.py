#!/usr/bin/env python3
"""
Tests for the Soundex phonetic algorithm in entity_resolution.utils.algorithms.
"""

from entity_resolution.utils.algorithms import soundex


class TestSoundex:
    """Test Soundex phonetic algorithm."""
    
    def test_basic_soundex(self):
        """Test basic Soundex encoding."""
        # Robert and Rupert should have same code
        assert soundex("Robert") == soundex("Rupert")
        
        # Smith variations
        assert soundex("Smith") == soundex("Smyth")
    
    def test_soundex_standard_cases(self):
        """Test standard Soundex examples."""
        # Classic examples from Soundex documentation
        assert soundex("Ashcraft") == soundex("Ashcroft")
        
        # Test that soundex produces consistent 4-char codes
        assert len(soundex("Washington")) == 4
        assert soundex("Washington").startswith("W")
    
    def test_soundex_empty_input(self):
        """Test Soundex with empty input."""
        assert soundex("") == "0000"
        assert soundex("   ") == "0000"
        assert soundex(None) == "0000" or soundex("") == "0000"
    
    def test_soundex_single_letter(self):
        """Test Soundex with single letter."""
        assert soundex("A") == "A000"
        assert soundex("Z") == "Z000"
    
    def test_soundex_case_insensitive(self):
        """Test Soundex is case-insensitive."""
        assert soundex("Smith") == soundex("SMITH")
        assert soundex("smith") == soundex("Smith")
        assert soundex("SmItH") == soundex("smith")
    
    def test_soundex_special_characters(self):
        """Test Soundex handles special characters."""
        # Should ignore non-alphabetic characters
        assert soundex("O'Brien") == soundex("OBrien")
        assert soundex("Smith-Jones") == soundex("SmithJones")[:4]
    
    def test_soundex_common_names(self):
        """Test Soundex on common names."""
        # Johnson variations
        johnson_code = soundex("Johnson")
        assert soundex("Jonson") == johnson_code
        
        # Similar names should have same first letter
        assert soundex("Lee")[0] == soundex("Leigh")[0]
    
    def test_soundex_length(self):
        """Test Soundex always returns 4 characters."""
        assert len(soundex("A")) == 4
        assert len(soundex("Smith")) == 4
        assert len(soundex("Washington")) == 4
        assert len(soundex("Schwarzenegger")) == 4

    def test_soundex_with_numbers(self):
        """Test Soundex with numbers in name."""
        # Numbers should be ignored
        result = soundex("Smith123")
        assert result.startswith("S")
        assert len(result) == 4
