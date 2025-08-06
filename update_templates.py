
from app import app, db
from models import Template

def update_template_religious_types():
    """Update existing templates to have proper religious_type values"""
    with app.app_context():
        try:
            # Update templates that don't have religious_type set
            templates = Template.query.filter_by(religious_type=None).all()
            
            for template in templates:
                # Set default religious_type based on template name or set to 'general'
                if 'hindu' in template.name.lower():
                    template.religious_type = 'hindu'
                elif 'muslim' in template.name.lower() or 'islamic' in template.name.lower():
                    template.religious_type = 'muslim'
                elif 'christian' in template.name.lower():
                    template.religious_type = 'christian'
                else:
                    template.religious_type = 'general'
            
            db.session.commit()
            print(f"✅ Updated {len(templates)} templates with religious_type values")
            
        except Exception as e:
            print(f"❌ Template update failed: {str(e)}")
            db.session.rollback()

if __name__ == "__main__":
    update_template_religious_types()
